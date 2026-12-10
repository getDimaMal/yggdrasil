"""Trusted owner-side controller; no inference and no runner write token.

The owner must independently verify protected ref policy, account and rights,
and retrieve actual run/job metadata from GitHub before calling claim or
finalize. These methods do not authenticate caller-supplied API metadata.
No CLI accepts an arbitrary log file as an execution authorization.
"""
from dataclasses import dataclass, replace
from pathlib import Path
import tempfile
import secrets
from auditor.runtime.authorization import (plan_from_approval, validate_reservation_binding,
    validate_gate, observe_workflow, verify_observation_continuity)
from auditor.runtime.publication import (candidate_publication, attach_observed_receipt,
    LIVE_SCHEMA, validate_live_bundle, validate_bundle, build_bundle, result_pointer)
from auditor.runtime.planning import append_validated_plan, verify_extension, claim_batch, reserve_batch
from auditor.protocols.wa_va_multi_agent_v1 import validate_identity
from auditor.integrity import digest, encode, require, HEX
from auditor.storage.store import GitReservationStore, StoreChecks
from auditor.runtime.context import require_execution_context, ExecutionContext, WorkflowIdentity
from auditor.storage.configuration import load_storage_configuration


@dataclass(frozen=True)
class _ResultCheck:
    identity: WorkflowIdentity | None = None

    def __call__(self,bundle,batch,claim_commit):
        if bundle.get("schema")==LIVE_SCHEMA:
            return validate_live_bundle(bundle,batch,claim_commit,identity=self.identity)
        return validate_bundle(bundle,batch,claim_commit)


# Explicit composition of the historical contract; no I/O at import.
PILOT_STORE_CHECKS = StoreChecks(validate_identity, reserve_batch, validate_gate,
                                _ResultCheck(), build_bundle, result_pointer)


def pilot_store(*, configuration, context=None):
    # Network destinations come from the reviewed deployment configuration,
    # not from the activation, plan, event or an arbitrary remote override.
    if not isinstance(configuration.remote, Path):
        require(configuration==load_storage_configuration(),"execution_storage_binding")
    checks=PILOT_STORE_CHECKS
    if context is not None:
        require(type(context) is ExecutionContext and configuration==context.storage,
                "execution_storage_binding")
        checks=replace(checks,result=_ResultCheck(context.identity))
    return GitReservationStore(checks=checks, configuration=configuration)


def reservation_candidate(previous,approval,*,identity):
    plan=plan_from_approval(approval,identity=identity)
    return plan,append_validated_plan(previous,plan)

def observed_claim_candidate(snapshot,plan,*,event,activation_sha,run,job,nonce,identity):
    binding=validate_reservation_binding(plan,snapshot,snapshot[0],activation_sha,event,identity=identity)
    observation=observe_workflow(run,job,run_id=binding["run_id"],
                                activation_sha=binding["activation_sha"],phase="claim",identity=identity)
    candidate=claim_batch(snapshot[1],binding=binding,nonce=nonce,observation=observation)
    verify_extension(snapshot[1],candidate,previous_commit=snapshot[0])
    return binding,candidate

def observed_result_candidate(snapshot,*,run,job,read_job_logs,identity):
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
        observation=observation,identity=identity)
    candidate,pointer=candidate_publication(previous,head,bundle,identity=identity)
    return candidate,bundle,pointer

class OwnerController:
    """Explicit transitions for an externally authenticated owner Git client.

    The Git client's credentials must not enter Actions. Only reviewed
    metadata and normalized results may be published. Do not retry ambiguous
    writes. A claim belongs only to the observed run, not to a later runner.
    """
    def __init__(self,store,*,context=None):
        require(type(store) is GitReservationStore and not store.read_only,
                "controller_store")
        self.context=require_execution_context(context,store)
        require(store.configuration==load_storage_configuration(),"execution_storage_binding")
        require(store.checks==replace(PILOT_STORE_CHECKS,result=_ResultCheck(context.identity)),
                "controller_store")
        self.store=store
    def reserve(self,approval,*,expected_head,publication_approved=False):
        require_execution_context(self.context,self.store)
        require(publication_approved is True,"publication_approval")
        with tempfile.TemporaryDirectory() as directory:
            head,previous=self.store._load(directory)
            require(head==expected_head,"store_stale_head")
            require(approval.get("revision")==self.context.reviewed_revision,"execution_revision")
            plan,candidate=reservation_candidate(previous,approval,identity=self.context.identity)
            sha,state_hash=self.store._publish(directory,head,previous,candidate,
                                                "Reserve approved academic pilot")
            return plan,{"reservation_commit":sha,"state_sha256":state_hash}
    def claim(self,plan,*,expected_head,event,activation_sha,run,job,publication_approved=False):
        require_execution_context(self.context,self.store)
        require(publication_approved is True,"publication_approval")
        with tempfile.TemporaryDirectory() as directory:
            head,previous=self.store._load(directory)
            require(head==expected_head,"store_stale_head")
            require(plan.get("revision")==self.context.reviewed_revision,"execution_revision")
            binding,candidate=observed_claim_candidate((head,previous),plan,event=event,
                activation_sha=activation_sha,run=run,job=job,nonce=secrets.token_hex(32),
                identity=self.context.identity)
            sha,state_hash=self.store._publish(directory,head,previous,candidate,
                                                "Claim approved academic pilot")
            return {**binding,"claim_commit":sha,"state_sha256":state_hash}
    def close(self, *, expected_head, reason, publication_approved=False):
        """Owner-approved abandonment after the applicable execution window."""
        require_execution_context(self.context,self.store)
        return self.store.close(expected_head=expected_head, reason=reason,
                                publication_approved=publication_approved)

    def finalize(self,*,expected_head,run,job,read_job_logs,publication_approved=False):
        require_execution_context(self.context,self.store)
        require(publication_approved is True,"publication_approval")
        with tempfile.TemporaryDirectory() as directory:
            head,previous=self.store._load(directory)
            require(head==expected_head,"store_stale_head")
            require(bool(previous["batches"]) and previous["batches"][-1]["revision"]
                    ==self.context.reviewed_revision,"execution_revision")
            candidate,bundle,pointer=observed_result_candidate((head,previous),
                run=run,job=job,read_job_logs=read_job_logs,identity=self.context.identity)
            sha,state_hash=self.store._publish(directory,head,previous,candidate,
                "Publish authenticated academic receipt",bundle=bundle)
            return {**pointer,"result_commit":sha,"state_sha256":state_hash}
