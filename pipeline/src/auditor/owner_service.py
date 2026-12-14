"""
Trusted owner-side controller; no inference and no runner write token.

The owner must independently verify protected ref policy, account and rights,
and retrieve actual run/job metadata from GitHub before calling claim or
finalize. These methods do not authenticate caller-supplied API metadata.
No CLI accepts an arbitrary log file as an execution authorization.
"""

import secrets
from dataclasses import dataclass

from features.inventory import MAX_ARTIFACT_BYTES, DataInventoryService, ExperimentInventoryService

from auditor.adapters.github import observe_workflow, verify_observation_continuity
from auditor.auditor_utils import require
from auditor.experiment import (
    ExperimentManifestService,
    ExperimentService,
    append_validated_plan,
    claim_batch,
    live_activation,
    plan_from_approval,
    require_execution_context,
    require_reviewed_profile,
    validate_activation_record,
    validate_identity,
    validate_reservation_binding,
    verify_transition,
)
from auditor.journal import GitJournal, JournalChecks
from auditor.journal_state import close_batch
from auditor.models.context import ExecutionContext
from auditor.models.infrastructure import JournalConfiguration, WorkflowIdentity
from auditor.models.receipts import RESULT_SCHEMA
from auditor.services.publication import (
    attach_observed_receipt,
    build_publication,
    validate_live_bundle,
)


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
        return validate_live_bundle(
            bundle, batch, claim_commit, identity=self.identity, experiment=self.experiment
        )


@dataclass(frozen=True)
class _BoundCheck:
    callback: object
    experiment: ExperimentService

    def __call__(self, *args, **kwargs):
        return self.callback(*args, experiment=self.experiment, **kwargs)


@dataclass(frozen=True)
class _ActivationCheck:
    experiment: ExperimentService
    identity: WorkflowIdentity

    def __call__(self, config, reservation, batch):
        return validate_activation_record(
            config, reservation, batch, identity=self.identity, experiment=self.experiment
        )


def _finalize_inventory(root, study, experiment, artifacts, *, provenance):
    inventory = ExperimentInventoryService(DataInventoryService(root))
    inventory.finalize_inventory(study, experiment, artifacts, provenance=provenance)


def journal_checks(experiment, identity=None):
    """Bind immutable, explicitly selected verification dependencies."""
    require(type(identity) is WorkflowIdentity, "execution_identity_missing")
    return JournalChecks(
        _BoundCheck(validate_identity, experiment),
        _ResultCheck(experiment, identity),
        _ActivationCheck(experiment, identity),
        _finalize_inventory,
        MAX_ARTIFACT_BYTES,
    )


def require_profile_storage(configuration, experiment):
    """The independently reviewed current journal belongs to exactly one profile."""
    require(type(configuration) is JournalConfiguration, "store_configuration")
    expected = experiment.profile.profile_blob
    require(configuration.profile_blob == expected, "execution_storage_profile")
    if configuration.experiment_directory is not None:
        require(
            configuration.experiment_directory.rsplit("/", 1)[-1]
            == experiment.profile.experiment_id,
            "execution_storage_experiment",
        )


def compose_journal(*, experiment, context=None):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require_profile_storage(context.journal, experiment)
    identity, journal, runtime = ExperimentManifestService.load_infrastructure(
        context.deployment, reviewed_revision=context.reviewed_revision
    )
    require(context.journal == journal, "execution_storage_binding")
    require(context.identity == identity, "execution_workflow_binding")
    require(context.runtime == runtime, "execution_runtime_binding")
    require_reviewed_profile(experiment, context.deployment)
    return GitJournal(checks=journal_checks(experiment, context.identity), configuration=journal)


def reservation_candidate(previous, approval, *, identity, experiment):
    plan = plan_from_approval(approval, identity=identity, experiment=experiment)
    return plan, append_validated_plan(previous, plan, experiment=experiment)


def observed_claim_candidate(
    snapshot, plan, *, event, activation_sha, run, job, nonce, identity, experiment
):
    binding = validate_reservation_binding(
        plan, snapshot, snapshot[0], activation_sha, event, identity=identity, experiment=experiment
    )
    observation = observe_workflow(
        run,
        job,
        run_id=binding["run_id"],
        activation_sha=binding["activation_sha"],
        phase="claim",
        identity=identity,
    )
    candidate = claim_batch(
        snapshot[1], binding=binding, nonce=nonce, observation=observation, experiment=experiment
    )
    verify_transition(snapshot[1], candidate, previous_commit=snapshot[0], experiment=experiment)
    return binding, candidate


def observed_closure_candidate(snapshot, *, run, job, identity, experiment):
    """Close with unknown usage only after observing the exact terminal run/job."""
    head, previous = snapshot
    require(bool(previous["batches"]), "journal_batch_terminal")
    batch = previous["batches"][-1]
    require(
        "claim" in batch and "result" not in batch and "closure" not in batch,
        "journal_batch_terminal",
    )
    claim = batch["claim"]
    observation = observe_workflow(
        run,
        job,
        run_id=claim["run_id"],
        activation_sha=claim["activation_sha"],
        phase="close",
        identity=identity,
    )
    verify_observation_continuity(claim, observation, identity=identity, phase="close")
    candidate = close_batch(
        previous,
        reason="unknown_outcome",
        identity_check=experiment.validate_identity,
        observation=observation,
    )
    verify_transition(previous, candidate, previous_commit=head, experiment=experiment)
    return candidate


def observed_result_candidate(snapshot, *, run, job, read_job_logs, identity, experiment):
    head, previous = snapshot
    require(bool(previous["batches"]), "result_claim")
    batch = previous["batches"][-1]
    require(
        "claim" in batch and "result" not in batch and "closure" not in batch,
        "result_already_finalized",
    )
    claim = batch["claim"]
    observation = observe_workflow(
        run,
        job,
        run_id=claim["run_id"],
        activation_sha=claim["activation_sha"],
        phase="finalize",
        identity=identity,
    )
    verify_observation_continuity(claim, observation, identity=identity)
    # The trusted owner reader must fetch the logs endpoint for this exact
    # repository/job ID. Never accept an unbound log string as publication input.
    require(callable(read_job_logs), "controller_job_log_reader")
    logs = read_job_logs(observation["repository"], observation["job_id"])
    bundle = attach_observed_receipt(
        logs,
        batch=batch,
        claim_commit=head,
        observation=observation,
        identity=identity,
        experiment=experiment,
    )
    candidate, pointer = build_publication(
        previous, head, bundle, identity=identity, experiment=experiment
    )
    return candidate, bundle, pointer


class OwnerService:
    """
    Explicit transitions for an externally authenticated owner Git client.

    The Git client's credentials must not enter Actions. Only reviewed
    metadata and normalized results may be published. Do not retry ambiguous
    writes. A claim belongs only to the observed run, not to a later runner.
    """

    def __init__(self, store, *, experiment, context=None):
        require(type(store) is GitJournal and not store.read_only, "controller_store")
        require_profile_storage(store.configuration, experiment)
        self.context = require_execution_context(context, store)
        identity, journal, runtime = ExperimentManifestService.load_infrastructure(
            context.deployment, reviewed_revision=context.reviewed_revision
        )
        require(store.configuration == journal, "execution_storage_binding")
        require(context.identity == identity, "execution_workflow_binding")
        require(context.runtime == runtime, "execution_runtime_binding")
        require_reviewed_profile(experiment, context.deployment)
        require(store.checks == journal_checks(experiment, context.identity), "controller_store")
        self.experiment = experiment
        self.store = store

    def reserve(self, approval, *, expected_head, publication_approved=False):
        require_execution_context(self.context, self.store)

        def transition(head, previous):
            require(
                approval.get("revision") == self.context.reviewed_revision, "execution_revision"
            )
            plan, candidate = reservation_candidate(
                previous, approval, identity=self.context.identity, experiment=self.experiment
            )
            return candidate, None, plan

        plan, sha, state_hash = self.store._publish_transition(
            expected_head=expected_head,
            publication_approved=publication_approved,
            build=transition,
            message="Reserve approved experiment",
        )
        return plan, {"reservation_commit": sha, "state_sha256": state_hash}

    def activate(self, approval, *, expected_head, publication_approved=False):
        require_execution_context(self.context, self.store)
        require(approval.get("revision") == self.context.reviewed_revision, "execution_revision")
        config = live_activation(
            approval, expected_head, identity=self.context.identity, experiment=self.experiment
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
            binding, candidate = observed_claim_candidate(
                snapshot,
                plan,
                event=event,
                activation_sha=activation_sha,
                run=run,
                job=job,
                nonce=secrets.token_hex(32),
                identity=self.context.identity,
                experiment=self.experiment,
            )
            return candidate, None, binding

        binding, sha, state_hash = self.store._publish_transition(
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
            candidate = observed_closure_candidate(
                (head, previous),
                run=run,
                job=job,
                identity=self.context.identity,
                experiment=self.experiment,
            )
            return candidate, None, None

        _, sha, state_hash = self.store._publish_transition(
            expected_head=expected_head,
            publication_approved=publication_approved,
            build=transition,
            message="Close observed terminal auditor batch",
        )
        return {"closure_commit": sha, "state_sha256": state_hash}

    def finalize(self, *, expected_head, run, job, read_job_logs, publication_approved=False):
        require_execution_context(self.context, self.store)

        def transition(head, previous):
            require(
                bool(previous["batches"])
                and previous["batches"][-1]["revision"] == self.context.reviewed_revision,
                "execution_revision",
            )
            candidate, bundle, pointer = observed_result_candidate(
                (head, previous),
                run=run,
                job=job,
                read_job_logs=read_job_logs,
                identity=self.context.identity,
                experiment=self.experiment,
            )
            return candidate, bundle, pointer

        pointer, sha, state_hash = self.store._publish_transition(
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
            plan = plan_from_approval(
                approval,
                identity=self.context.identity,
                experiment=self.experiment,
                now=state["batches"][0]["reserved_at"],
            )
            record = {"approval": approval, "plan": plan}
        return self.store.finalize_inventory(
            expected_head=expected_head, approval=record, publication_approved=publication_approved
        )
