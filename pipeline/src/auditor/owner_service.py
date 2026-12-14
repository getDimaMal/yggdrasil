"""
Trusted owner-side controller; no inference and no runner write token.

The owner must independently verify protected ref policy, account and rights,
and retrieve actual run/job metadata from GitHub before calling claim or
finalize. These methods do not authenticate caller-supplied API metadata.
No CLI accepts an arbitrary log file as an execution authorization.
"""

import secrets

from auditor.auditor_utils import require
from auditor.experiment import (
    ExperimentManifestService,
    require_execution_context,
    require_profile_storage,
    require_reviewed_profile,
)
from auditor.journal import JournalStorage, close_batch


def reservation_candidate(previous, approval, *, identity, planning, authorization):
    plan = authorization.plan_from_approval(approval, identity=identity)
    return plan, planning.append_validated_plan(previous, plan)


def observed_claim_candidate(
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


def observed_closure_candidate(snapshot, *, run, job, identity, experiment, planning, github):
    """Close with unknown usage only after observing the exact terminal run/job."""
    head, previous = snapshot
    require(bool(previous["batches"]), "journal_batch_terminal")
    batch = previous["batches"][-1]
    require(
        "claim" in batch and "result" not in batch and "closure" not in batch,
        "journal_batch_terminal",
    )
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


def observed_result_candidate(
    snapshot, *, run, job, read_job_logs, identity, experiment, planning, github, publication
):
    head, previous = snapshot
    require(bool(previous["batches"]), "result_claim")
    batch = previous["batches"][-1]
    require(
        "claim" in batch and "result" not in batch and "closure" not in batch,
        "result_already_finalized",
    )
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
        previous, head, bundle, identity=identity, experiment=experiment, planning=planning
    )
    return candidate, bundle, pointer


class OwnerService:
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
            plan, candidate = reservation_candidate(
                previous,
                approval,
                identity=self.context.identity,
                planning=self.planning,
                authorization=self.authorization,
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
        config = self.authorization.live_activation(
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
            binding, candidate = observed_claim_candidate(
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
                planning=self.planning,
                github=self.github,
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
                planning=self.planning,
                github=self.github,
                publication=self.publication,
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
            plan = self.authorization.plan_from_approval(
                approval, identity=self.context.identity, now=state["batches"][0]["reserved_at"]
            )
            record = {"approval": approval, "plan": plan}
        return self.store.finalize_inventory(
            expected_head=expected_head, approval=record, publication_approved=publication_approved
        )
