"""Trusted owner-side controller; no inference and no runner write token.

The owner must independently verify protected ref policy, account and rights,
and retrieve actual run/job metadata from GitHub before calling claim or
finalize. These methods do not authenticate caller-supplied API metadata.
No CLI accepts an arbitrary log file as an execution authorization.
"""
from pathlib import Path
import tempfile
import secrets
from auditor.runtime.authorization import plan_from_approval, validate_reservation_binding, validate_gate
from auditor.runtime.receipts import (candidate_publication, attach_observed_receipt, JOB_NAME,
    LIVE_SCHEMA, validate_live_bundle, validate_bundle, build_bundle, result_pointer)
from auditor.runtime.planning import append_validated_plan, verify_extension, claim_batch, reserve_batch
from auditor.protocols.wa_va_multi_agent_v1 import validate_identity
from auditor.integrity import digest, encode, require, HEX
from auditor.storage.store import GitReservationStore, StoreChecks


def _validate_result(bundle,batch,claim_commit):
    if bundle.get("schema")==LIVE_SCHEMA:
        return validate_live_bundle(bundle,batch,claim_commit)
    return validate_bundle(bundle,batch,claim_commit)


# Explicit composition of the historical contract; no I/O at import.
PILOT_STORE_CHECKS = StoreChecks(validate_identity, reserve_batch, validate_gate,
                                _validate_result, build_bundle, result_pointer)


def pilot_store(**kwargs):
    return GitReservationStore(checks=PILOT_STORE_CHECKS, **kwargs)


def reservation_candidate(previous,approval):
    plan=plan_from_approval(approval)
    return plan,append_validated_plan(previous,plan)

def observed_claim_candidate(snapshot,plan,*,event,activation_sha,job,nonce):
    require(isinstance(job,dict) and job.get("name")==JOB_NAME
        and str(job.get("run_id"))==event["run_id"]
        and job.get("status")=="in_progress","controller_observed_job")
    binding=validate_reservation_binding(plan,snapshot,snapshot[0],activation_sha,event)
    candidate=claim_batch(snapshot[1],binding=binding,nonce=nonce)
    verify_extension(snapshot[1],candidate,previous_commit=snapshot[0])
    return binding,candidate

def observed_result_candidate(snapshot,*,job,logs):
    head,previous=snapshot
    require(bool(previous["batches"]),"result_claim")
    batch=previous["batches"][-1]
    require("claim" in batch and "result" not in batch and "closure" not in batch,
            "result_already_finalized")
    require(isinstance(job,dict) and job.get("name")==JOB_NAME
        and str(job.get("run_id"))==batch["claim"]["run_id"]
        and job.get("status")=="completed" and job.get("conclusion")=="success",
        "controller_observed_job")
    bundle=attach_observed_receipt(logs,batch=batch,claim_commit=head,
        run_id=str(job["run_id"]),job_id=str(job["id"]))
    candidate,pointer=candidate_publication(previous,head,bundle)
    return candidate,bundle,pointer

class OwnerController:
    """Explicit transitions for an externally authenticated owner Git client.

    The Git client's credentials must not enter Actions. Only reviewed
    metadata and normalized results may be published. Do not retry ambiguous
    writes. A claim belongs only to the observed run, not to a later runner.
    """
    def __init__(self,store):
        require(type(store) is GitReservationStore and not store.read_only
                and store.checks is PILOT_STORE_CHECKS, "controller_store")
        self.store=store
    def reserve(self,approval,*,expected_head,publication_approved=False):
        require(publication_approved is True,"publication_approval")
        with tempfile.TemporaryDirectory() as directory:
            head,previous=self.store._load(directory)
            require(head==expected_head,"store_stale_head")
            plan,candidate=reservation_candidate(previous,approval)
            sha,state_hash=self.store._publish(directory,head,previous,candidate,
                                                "Reserve approved academic pilot")
            return plan,{"reservation_commit":sha,"state_sha256":state_hash}
    def claim(self,plan,*,expected_head,event,activation_sha,job,publication_approved=False):
        require(publication_approved is True,"publication_approval")
        with tempfile.TemporaryDirectory() as directory:
            head,previous=self.store._load(directory)
            require(head==expected_head,"store_stale_head")
            binding,candidate=observed_claim_candidate((head,previous),plan,event=event,
                activation_sha=activation_sha,job=job,nonce=secrets.token_hex(32))
            sha,state_hash=self.store._publish(directory,head,previous,candidate,
                                                "Claim approved academic pilot")
            return {**binding,"claim_commit":sha,"state_sha256":state_hash}
    def close(self, *, expected_head, reason, publication_approved=False):
        """Owner-approved abandonment after the applicable execution window."""
        return self.store.close(expected_head=expected_head, reason=reason,
                                publication_approved=publication_approved)

    def finalize(self,*,expected_head,job,logs,publication_approved=False):
        require(publication_approved is True,"publication_approval")
        with tempfile.TemporaryDirectory() as directory:
            head,previous=self.store._load(directory)
            require(head==expected_head,"store_stale_head")
            candidate,bundle,pointer=observed_result_candidate((head,previous),job=job,logs=logs)
            sha,state_hash=self.store._publish(directory,head,previous,candidate,
                "Publish authenticated academic receipt",bundle=bundle)
            return {**pointer,"result_commit":sha,"state_sha256":state_hash}
