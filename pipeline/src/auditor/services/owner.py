"""Trusted owner-side controller; no inference and no runner write token.

The owner must independently verify protected ref policy, account and rights,
and retrieve actual run/job metadata from GitHub before calling claim or
finalize. These methods do not authenticate caller-supplied API metadata.
No CLI accepts an arbitrary log file as an execution authorization.
"""
from dataclasses import dataclass
from pathlib import Path
import secrets
from auditor.services.authorization import (plan_from_approval, validate_reservation_binding,
    validate_gate)
from auditor.adapters.github import observe_workflow, verify_observation_continuity
from auditor.services.publication import (candidate_publication, attach_observed_receipt,
    validate_live_bundle, validate_historical_live_bundle, validate_bundle, build_bundle, result_pointer)
from auditor.models.receipts import RESULT_SCHEMA
from auditor.config.loaders import decode_historical_result
from auditor.services.planning import append_validated_plan, verify_extension, claim_batch, reserve_batch
from auditor.services.planning import validate_identity
from auditor.services.experiment import Experiment
from auditor.models.integrity import require
from auditor.storages.store import GitReservationStore, StoreChecks
from auditor.models.context import ExecutionContext, WorkflowIdentity, StoreConfiguration
from auditor.services.authorization import require_execution_context, require_reviewed_profile
from auditor.config.loaders import load_reviewed_storage


@dataclass(frozen=True)
class _ResultCheck:
    experiment: Experiment
    identity: WorkflowIdentity | None = None

    def __call__(self,bundle,batch,claim_commit):
        require(isinstance(bundle, dict), "result_schema")
        current = bundle.get("schema") == RESULT_SCHEMA
        if self.experiment.profile.historical is None:
            require(current and bundle.get("mode") == "academic_live", "result_schema")
            return validate_live_bundle(bundle,batch,claim_commit,identity=self.identity,
                                        experiment=self.experiment)
        if bundle.get("mode") == "academic_live":
            identity = self.identity
            observation = batch.get("claim", {}).get("observation")
            if identity is not None and isinstance(observation, dict):
                # An archived workflow remains bound to its pinned provenance,
                # not to a later reviewed launch context. Full observation
                # validation still checks all fields against the selected identity.
                historical = self.experiment.profile.historical.identity
                if all(observation.get(k) == v for k, v in (
                    ("repository", historical.repository), ("workflow", historical.workflow),
                    ("workflow_id", historical.workflow_id), ("workflow_name", historical.workflow_name),
                    ("job", historical.job_name), ("branch", historical.ref))):
                    identity = historical
            validator = validate_live_bundle if current else validate_historical_live_bundle
            return validator(bundle,batch,claim_commit,identity=identity,experiment=self.experiment)
        if not current:
            bundle = decode_historical_result(bundle, mode="offline_mock")
        return validate_bundle(bundle,batch,claim_commit,experiment=self.experiment)


@dataclass(frozen=True)
class _BoundCheck:
    callback: object
    experiment: Experiment

    def __call__(self, *args, **kwargs):
        return self.callback(*args, experiment=self.experiment, **kwargs)


def store_checks(experiment, identity=None):
    """Bind immutable, explicitly selected verification dependencies."""
    if experiment.profile.historical is None:
        require(type(identity) is WorkflowIdentity, "execution_identity_missing")
    return StoreChecks(_BoundCheck(validate_identity, experiment),
        _BoundCheck(reserve_batch, experiment), _BoundCheck(validate_gate, experiment),
        _ResultCheck(experiment, identity), _BoundCheck(build_bundle, experiment),
        _BoundCheck(result_pointer, experiment))


def require_profile_storage(configuration, experiment):
    """The independently reviewed current journal belongs to exactly one profile."""
    require(type(configuration) is StoreConfiguration, "store_configuration")
    expected = experiment.profile.profile_blob if experiment.profile.historical is None else None
    require(configuration.profile_blob == expected, "execution_storage_profile")


def pilot_store(*, configuration, experiment, context=None, deployment=None):
    require_profile_storage(configuration, experiment)
    if experiment.profile.historical is None:
        require(type(context) is ExecutionContext, "execution_context_missing")
    # Network destinations come from the reviewed deployment configuration.
    if context is not None:
        require(type(context) is ExecutionContext and (deployment is None or deployment == context.deployment),
                "execution_storage_binding")
        deployment = context.deployment
    if not isinstance(configuration.remote, Path):
        require(configuration==load_reviewed_storage(deployment),"execution_storage_binding")
    if context is not None:
        require(type(context) is ExecutionContext and configuration==context.storage,
                "execution_storage_binding")
        require_reviewed_profile(experiment, context.deployment)
    checks=store_checks(experiment, None if context is None else context.identity)
    return GitReservationStore(checks=checks, configuration=configuration)


def reservation_candidate(previous,approval,*,identity,experiment):
    plan=plan_from_approval(approval,identity=identity,experiment=experiment)
    return plan,append_validated_plan(previous,plan,experiment=experiment)

def observed_claim_candidate(snapshot,plan,*,event,activation_sha,run,job,nonce,identity,experiment):
    binding=validate_reservation_binding(plan,snapshot,snapshot[0],activation_sha,event,identity=identity,experiment=experiment)
    observation=observe_workflow(run,job,run_id=binding["run_id"],
                                activation_sha=binding["activation_sha"],phase="claim",identity=identity)
    candidate=claim_batch(snapshot[1],binding=binding,nonce=nonce,observation=observation,experiment=experiment)
    verify_extension(snapshot[1],candidate,previous_commit=snapshot[0],experiment=experiment)
    return binding,candidate

def observed_result_candidate(snapshot,*,run,job,read_job_logs,identity,experiment):
    head,previous=snapshot
    require(bool(previous["batches"]),"result_claim")
    batch=previous["batches"][-1]
    require("claim" in batch and "result" not in batch and "closure" not in batch,
            "result_already_finalized")
    claim=batch["claim"]
    observation=observe_workflow(run,job,run_id=claim["run_id"],
                                activation_sha=claim["activation_sha"],phase="finalize",identity=identity)
    verify_observation_continuity(claim,observation,identity=identity)
    # The trusted owner reader must fetch the logs endpoint for this exact
    # repository/job ID. Never accept an unbound log string as publication input.
    require(callable(read_job_logs),"controller_job_log_reader")
    logs=read_job_logs(observation["repository"],observation["job_id"])
    bundle=attach_observed_receipt(logs,batch=batch,claim_commit=head,
        observation=observation,identity=identity,experiment=experiment)
    candidate,pointer=candidate_publication(previous,head,bundle,identity=identity,experiment=experiment)
    return candidate,bundle,pointer

class OwnerService:
    """Explicit transitions for an externally authenticated owner Git client.

    The Git client's credentials must not enter Actions. Only reviewed
    metadata and normalized results may be published. Do not retry ambiguous
    writes. A claim belongs only to the observed run, not to a later runner.
    """
    def __init__(self,store,*,experiment,context=None):
        require(type(store) is GitReservationStore and not store.read_only,
                "controller_store")
        require_profile_storage(store.configuration, experiment)
        self.context=require_execution_context(context,store)
        require(store.configuration==load_reviewed_storage(context.deployment),"execution_storage_binding")
        require_reviewed_profile(experiment, context.deployment)
        require(store.checks==store_checks(experiment,context.identity),
                "controller_store")
        self.experiment=experiment
        self.store=store
    def reserve(self,approval,*,expected_head,publication_approved=False):
        require_execution_context(self.context,self.store)
        def transition(head, previous):
            require(approval.get("revision")==self.context.reviewed_revision,"execution_revision")
            plan,candidate=reservation_candidate(previous,approval,identity=self.context.identity,experiment=self.experiment)
            return candidate,None,plan
        plan,sha,state_hash=self.store._publish_transition(
            expected_head=expected_head,publication_approved=publication_approved,
            build=transition,message="Reserve approved academic pilot")
        return plan,{"reservation_commit":sha,"state_sha256":state_hash}

    def claim(self,plan,*,expected_head,event,activation_sha,run,job,publication_approved=False):
        require_execution_context(self.context,self.store)
        def transition(head, previous):
            require(plan.get("revision")==self.context.reviewed_revision,"execution_revision")
            binding,candidate=observed_claim_candidate((head,previous),plan,event=event,
                activation_sha=activation_sha,run=run,job=job,nonce=secrets.token_hex(32),
                identity=self.context.identity,experiment=self.experiment)
            return candidate,None,binding
        binding,sha,state_hash=self.store._publish_transition(
            expected_head=expected_head,publication_approved=publication_approved,
            build=transition,message="Claim approved academic pilot")
        return {**binding,"claim_commit":sha,"state_sha256":state_hash}

    def close(self, *, expected_head, reason, publication_approved=False):
        """Owner-approved abandonment after the applicable execution window."""
        require_execution_context(self.context,self.store)
        return self.store.close(expected_head=expected_head, reason=reason,
                                publication_approved=publication_approved)

    def finalize(self,*,expected_head,run,job,read_job_logs,publication_approved=False):
        require_execution_context(self.context,self.store)
        def transition(head,previous):
            require(bool(previous["batches"]) and previous["batches"][-1]["revision"]
                    ==self.context.reviewed_revision,"execution_revision")
            candidate,bundle,pointer=observed_result_candidate((head,previous),
                run=run,job=job,read_job_logs=read_job_logs,identity=self.context.identity,experiment=self.experiment)
            return candidate,bundle,pointer
        pointer,sha,state_hash=self.store._publish_transition(
            expected_head=expected_head,publication_approved=publication_approved,
            build=transition,message="Publish authenticated academic receipt")
        return {**pointer,"result_commit":sha,"state_sha256":state_hash}
