"""Trusted owner-side controller; no inference and no runner write token.

The owner must independently verify protected ref policy, account and rights,
and retrieve actual run/job metadata from GitHub before calling claim or
finalize. These methods do not authenticate caller-supplied API metadata.
No CLI accepts an arbitrary log file as an execution authorization.
"""
from pathlib import Path
import tempfile
import secrets
from review_academic_approval import plan_from_approval
from review_academic_live_receipt import candidate_publication,attach_observed_receipt,JOB_NAME
from review_adapters import digest,encode
from review_execution import validate_reservation_binding
from review_journal import append_validated_plan,verify_extension,claim_batch
from review_git_store import GitReservationStore
from review_ledger import require,HEX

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
    require("claim" in batch and "result" not in batch,"result_already_finalized")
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
        require(type(store) is GitReservationStore and not store.read_only,
                "controller_store")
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
    def finalize(self,*,expected_head,job,logs,publication_approved=False):
        require(publication_approved is True,"publication_approval")
        with tempfile.TemporaryDirectory() as directory:
            head,previous=self.store._load(directory)
            require(head==expected_head,"store_stale_head")
            candidate,bundle,pointer=observed_result_candidate((head,previous),job=job,logs=logs)
            sha,state_hash=self.store._publish(directory,head,previous,candidate,
                "Publish authenticated academic receipt",bundle=bundle)
            return {**pointer,"result_commit":sha,"state_sha256":state_hash}
