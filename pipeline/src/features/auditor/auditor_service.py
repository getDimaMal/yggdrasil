"""
Auditor composition and trusted owner-side lifecycle; no inference or runner write token.

The owner must independently verify protected ref policy, account and rights,
and retrieve actual run/job metadata from GitHub before claiming or
recording results. These methods do not authenticate caller-supplied API metadata.
No CLI accepts an arbitrary log file as an execution authorization.
"""

import secrets
from dataclasses import dataclass

from . import journal
from .auditor_utils import require
from .execution import (
    ExecutionPublicationService,
    ExecutionRunnerService,
    ExecutionService,
    GitHubAdapter,
    verify_runner_context,
)
from .experiment import (
    MAX_CONFIG_BYTES,
    ExperimentAuthorizationService,
    ExperimentManifestService,
    ExperimentPlanningService,
    ExperimentService,
    require_execution_context,
    require_profile_storage,
    require_reviewed_profile,
)
from .journal import (
    JournalChecks,
    JournalState,
    JournalStorage,
    close_batch,
    get_journal_state,
    require_claimed_batch,
)
from .models.infrastructure_model import ExecutionContext, WorkflowIdentity
from .models.receipt_model import RESULT_SCHEMA


def compose_planning(experiment):
    return ExperimentPlanningService(experiment, journal)


def compose_github():
    return GitHubAdapter(journal)


def compose_publication():
    return ExecutionPublicationService(compose_github().verify_observation_continuity, journal)


def compose_experiment_services(experiment, *, github=None):
    planning = compose_planning(experiment)
    github = compose_github() if github is None else github
    authorization = ExperimentAuthorizationService(
        planning,
        validate_observation=github.validate_observation,
        verify_runner_context=verify_runner_context,
    )
    return planning, authorization


def compose_authorization(experiment):
    return compose_experiment_services(experiment)[1]


@dataclass(frozen=True)
class _ResultCheck:
    experiment: ExperimentService
    identity: WorkflowIdentity | None = None

    def __call__(self, bundle, batch, claim_commit):
        require(
            isinstance(bundle, dict)
            and bundle.get("schema") == RESULT_SCHEMA
            and bundle.get("mode") == "live",
            "result_schema",
        )
        require(type(self.identity) is WorkflowIdentity, "execution_identity_missing")
        return compose_publication().validate_live_bundle(
            bundle, batch, claim_commit, identity=self.identity, experiment=self.experiment
        )


@dataclass(frozen=True)
class _IdentityCheck:
    experiment: ExperimentService

    def __call__(self, identity):
        return compose_planning(self.experiment).validate_identity(identity)


@dataclass(frozen=True)
class _ActivationCheck:
    experiment: ExperimentService
    identity: WorkflowIdentity

    def __call__(self, config, reservation, batch):
        return compose_authorization(self.experiment).validate_activation_record(
            config, reservation, batch, identity=self.identity
        )


def compose_journal_checks(experiment, identity, *, finalize_inventory, max_artifact_bytes):
    """Bind immutable, explicitly selected verification dependencies."""
    require(type(identity) is WorkflowIdentity, "execution_identity_missing")
    return JournalChecks(
        _IdentityCheck(experiment),
        _ResultCheck(experiment, identity),
        _ActivationCheck(experiment, identity),
        finalize_inventory,
        max_artifact_bytes,
    )


def compose_journal(*, experiment, context, checks):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require_profile_storage(context.journal, experiment)
    identity, journal, runtime = ExperimentManifestService.load_infrastructure(
        context.deployment, reviewed_revision=context.reviewed_revision
    )
    require(context.journal == journal, "execution_storage_binding")
    require(context.identity == identity, "execution_workflow_binding")
    require(context.runtime == runtime, "execution_runtime_binding")
    require_reviewed_profile(experiment, context.deployment)
    return JournalStorage(checks=checks, configuration=journal)


def compose_auditor(store, *, experiment, context, expected_checks):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require(type(experiment) is ExperimentService, "execution_experiment_missing")
    github = compose_github()
    planning, authorization = compose_experiment_services(experiment, github=github)
    return AuditorService(
        store,
        experiment=experiment,
        context=context,
        planning=planning,
        authorization=authorization,
        expected_checks=expected_checks,
        github=github,
        publication=ExecutionPublicationService(github.verify_observation_continuity, journal),
    )


def compose_runner(experiment, *, compose_store):
    planning, authorization = compose_experiment_services(experiment)
    return ExecutionRunnerService(
        experiment,
        ExecutionService(experiment, planning),
        authorization,
        compose_store=compose_store,
        max_config_bytes=MAX_CONFIG_BYTES,
        review_profile=require_reviewed_profile,
    )


def build_reservation_candidate(previous, approval, *, identity, planning, authorization):
    plan = authorization.build_plan_from_approval(approval, identity=identity)
    return plan, planning.append_validated_plan(previous, plan)


def build_observed_claim_candidate(
    snapshot,
    plan,
    *,
    event,
    activation_sha,
    run,
    job,
    nonce,
    identity,
    planning,
    authorization,
    github,
):
    binding = authorization.validate_reservation_binding(
        plan, snapshot, snapshot[0], activation_sha, event, identity=identity
    )
    observation = github.observe_workflow(
        run,
        job,
        run_id=binding["run_id"],
        activation_sha=binding["activation_sha"],
        phase="claim",
        identity=identity,
    )
    candidate = planning.claim_batch(
        snapshot[1], binding=binding, nonce=nonce, observation=observation
    )
    planning.verify_transition(snapshot[1], candidate, previous_commit=snapshot[0])
    return binding, candidate


def build_observed_closure_candidate(snapshot, *, run, job, identity, experiment, planning, github):
    """Close with unknown usage only after observing the exact terminal run/job."""
    head, previous = snapshot
    require(bool(previous["batches"]), "journal_batch_terminal")
    batch = previous["batches"][-1]
    require(get_journal_state(previous) is JournalState.CLAIMED, "journal_batch_terminal")
    claim = batch["claim"]
    observation = github.observe_workflow(
        run,
        job,
        run_id=claim["run_id"],
        activation_sha=claim["activation_sha"],
        phase="close",
        identity=identity,
    )
    github.verify_observation_continuity(claim, observation, identity=identity, phase="close")
    candidate = close_batch(
        previous,
        reason="unknown_outcome",
        identity_check=experiment.validate_identity,
        observation=observation,
    )
    planning.verify_transition(previous, candidate, previous_commit=head)
    return candidate


def build_observed_result_candidate(
    snapshot, *, run, job, read_job_logs, identity, experiment, github, publication
):
    head, previous = snapshot
    batch = require_claimed_batch(previous)
    claim = batch["claim"]
    observation = github.observe_workflow(
        run,
        job,
        run_id=claim["run_id"],
        activation_sha=claim["activation_sha"],
        phase="finalize",
        identity=identity,
    )
    github.verify_observation_continuity(claim, observation, identity=identity)
    # The trusted owner reader must fetch the logs endpoint for this exact
    # repository/job ID. Never accept an unbound log string as publication input.
    require(callable(read_job_logs), "controller_job_log_reader")
    logs = read_job_logs(observation["repository"], observation["job_id"])
    bundle = publication.attach_observed_receipt(
        logs,
        batch=batch,
        claim_commit=head,
        observation=observation,
        identity=identity,
        experiment=experiment,
    )
    candidate, pointer = publication.build_publication(
        previous, head, bundle, identity=identity, experiment=experiment
    )
    return candidate, bundle, pointer


class AuditorService:
    """
    Explicit transitions for an externally authenticated owner Git client.

    Construct through the reviewed Auditor composition. Injected services and
    expected journal checks are trusted wiring, not caller-supplied metadata.

    The Git client's credentials must not enter Actions. Only reviewed
    metadata and normalized results may be published. Do not retry ambiguous
    writes. A claim belongs only to the observed run, not to a later runner.
    """

    def __init__(
        self,
        store,
        *,
        experiment,
        context,
        planning,
        authorization,
        expected_checks,
        github,
        publication,
    ):
        require(type(store) is JournalStorage and not store.read_only, "controller_store")
        require_profile_storage(store.configuration, experiment)
        self.context = require_execution_context(context, store)
        identity, journal, runtime = ExperimentManifestService.load_infrastructure(
            context.deployment, reviewed_revision=context.reviewed_revision
        )
        require(store.configuration == journal, "execution_storage_binding")
        require(context.identity == identity, "execution_workflow_binding")
        require(context.runtime == runtime, "execution_runtime_binding")
        require_reviewed_profile(experiment, context.deployment)
        require(store.checks == expected_checks, "controller_store")
        self.experiment = experiment
        self.store = store
        self.planning = planning
        self.authorization = authorization
        self.github = github
        self.publication = publication

    def reserve(self, approval, *, expected_head, publication_approved=False):
        require_execution_context(self.context, self.store)

        def transition(head, previous):
            require(
                approval.get("revision") == self.context.reviewed_revision, "execution_revision"
            )
            plan, candidate = build_reservation_candidate(
                previous,
                approval,
                identity=self.context.identity,
                planning=self.planning,
                authorization=self.authorization,
            )
            return candidate, None, plan

        plan, sha, state_hash = self.store.publish_transition(
            expected_head=expected_head,
            publication_approved=publication_approved,
            build=transition,
            message="Reserve approved experiment",
        )
        return plan, {"reservation_commit": sha, "state_sha256": state_hash}

    def activate(self, approval, *, expected_head, publication_approved=False):
        require_execution_context(self.context, self.store)
        require(approval.get("revision") == self.context.reviewed_revision, "execution_revision")
        config = self.authorization.build_activation(
            approval, expected_head, identity=self.context.identity
        )
        return self.store.activate(
            config, expected_head=expected_head, publication_approved=publication_approved
        )

    def claim(
        self, plan, *, expected_head, event, activation_sha, run, job, publication_approved=False
    ):
        require_execution_context(self.context, self.store)
        require(expected_head == activation_sha, "store_stale_head")
        snapshot = self.store.read_reservation(event.get("before"), activation_sha=activation_sha)

        def transition(head, previous):
            require(plan.get("revision") == self.context.reviewed_revision, "execution_revision")
            require(head == activation_sha and previous == snapshot[1], "store_stale_head")
            binding, candidate = build_observed_claim_candidate(
                snapshot,
                plan,
                event=event,
                activation_sha=activation_sha,
                run=run,
                job=job,
                nonce=secrets.token_hex(32),
                identity=self.context.identity,
                planning=self.planning,
                authorization=self.authorization,
                github=self.github,
            )
            return candidate, None, binding

        binding, sha, state_hash = self.store.publish_transition(
            expected_head=expected_head,
            publication_approved=publication_approved,
            build=transition,
            message="Claim approved experiment",
        )
        return {**binding, "claim_commit": sha, "state_sha256": state_hash}

    def close(self, *, expected_head, reason, run=None, job=None, publication_approved=False):
        """Abandon after expiry, or with trusted terminal run/job evidence."""
        require_execution_context(self.context, self.store)
        if run is None and job is None:
            return self.store.close(
                expected_head=expected_head,
                reason=reason,
                publication_approved=publication_approved,
            )
        require(
            run is not None and job is not None and reason == "unknown_outcome",
            "journal_closure_claim",
        )

        def transition(head, previous):
            require(
                bool(previous["batches"])
                and previous["batches"][-1]["revision"] == self.context.reviewed_revision,
                "execution_revision",
            )
            candidate = build_observed_closure_candidate(
                (head, previous),
                run=run,
                job=job,
                identity=self.context.identity,
                experiment=self.experiment,
                planning=self.planning,
                github=self.github,
            )
            return candidate, None, None

        _, sha, state_hash = self.store.publish_transition(
            expected_head=expected_head,
            publication_approved=publication_approved,
            build=transition,
            message="Close observed terminal auditor batch",
        )
        return {"closure_commit": sha, "state_sha256": state_hash}

    def record_result(self, *, expected_head, run, job, read_job_logs, publication_approved=False):
        require_execution_context(self.context, self.store)

        def transition(head, previous):
            require(
                bool(previous["batches"])
                and previous["batches"][-1]["revision"] == self.context.reviewed_revision,
                "execution_revision",
            )
            candidate, bundle, pointer = build_observed_result_candidate(
                (head, previous),
                run=run,
                job=job,
                read_job_logs=read_job_logs,
                identity=self.context.identity,
                experiment=self.experiment,
                github=self.github,
                publication=self.publication,
            )
            return candidate, bundle, pointer

        pointer, sha, state_hash = self.store.publish_transition(
            expected_head=expected_head,
            publication_approved=publication_approved,
            build=transition,
            message="Publish authenticated academic receipt",
        )
        return {**pointer, "result_commit": sha, "state_sha256": state_hash}

    def finalize_inventory(self, *, expected_head, approval=None, publication_approved=False):
        """Retain a terminal experiment in place. Never grant execution authority."""
        require_execution_context(self.context, self.store)
        record = None
        if approval is not None:
            head, state = self.store.read()
            require(head == expected_head, "store_stale_head")
            require(len(state["batches"]) == 1, "store_finalization_terminal")
            # An unactivated reservation has no persisted approval bytes yet.
            # Reconstruct the approved plan at its original reservation time.
            plan = self.authorization.build_plan_from_approval(
                approval, identity=self.context.identity, now=state["batches"][0]["reserved_at"]
            )
            record = {"approval": approval, "plan": plan}
        return self.store.finalize_inventory(
            expected_head=expected_head, approval=record, publication_approved=publication_approved
        )
