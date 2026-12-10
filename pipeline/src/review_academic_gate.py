"""Academic-pilot gate validation; never grants live execution authority.

The controller must obtain trusted run metadata independently from GitHub,
publish a claim with an atomic lease, and verify its readback. The runner
must independently check the same binding. This module implements neither
remote publication nor provider calls and has no live entry point.
"""
import json
from datetime import datetime, timezone

from review_academic_plan import candidate_plan
from review_adapters import encode, digest
from review_execution import REPOSITORY, BRANCH, activation_message, validate_reservation_binding
from review_journal import claim_batch, verify_extension
from review_ledger import require, HEX, utc
from review_runtime import verify_context

FILE = "pipeline/.academic-activation.json"
# Historical provenance of completed YGG-046 receipts. The YAML is retired;
# keep this identity stable when introducing a different execution workflow.
WORKFLOW = REPOSITORY + "/.github/workflows/ygg046-academic-pilot.yml@" + BRANCH
JOB = "academic_pilot"
MAX_CONFIG_BYTES = 32_768

def activation_config(plan, reservation_commit):
    require(isinstance(reservation_commit,str) and HEX.fullmatch(reservation_commit),
            "academic_reservation_head")
    return encode({"plan":plan,"reservation_commit":reservation_commit})

def verify_activation(*, plan, prepared, snapshot, config, env, raw_event,
                      head, parents, message, changes, now=None, approval=None):
    """Validate immutable activation metadata, not an attestation or grant.

    Activation must add only a canonical metadata file to a previously
    reviewed revision. It cannot change Python, workflow or source inputs.
    Raw Git facts must come from the checked-out object, not user input.
    """
    prepared=tuple(prepared)
    expected=candidate_plan(prepared, activation_id=plan["activation_id"],
        approval_ref=plan["approval_ref"], revision=plan["revision"],
        expires_at=plan["expires_at"], rights_ref=plan["rights_ref"])
    require(encode(plan)==encode(expected),"academic_plan_binding")
    reservation=snapshot[0]
    if approval is None:
        expected_config=activation_config(plan,reservation)
    else:
        from review_academic_approval import live_config, plan_from_approval
        require(encode(plan)==encode(plan_from_approval(approval,now=now)),"owner_approval_plan")
        expected_config=live_config(approval,reservation,now=now)
    require(isinstance(config,bytes) and len(config)<=MAX_CONFIG_BYTES
            and config==expected_config,"academic_activation_config")
    require(changes==["A\t"+FILE] and env.get("GITHUB_JOB")==JOB,
            "academic_activation_tree")
    context=verify_context(env,raw_event,head=head,parents=parents,message=message,
        expected_message=activation_message(plan,reservation),expected_workflow=WORKFLOW)
    event=dict(repository=env["GITHUB_REPOSITORY"],ref=env["GITHUB_REF"],
        actor=env["GITHUB_ACTOR"],event_name="push",run_attempt=1,
        before=raw_event["before"],after=raw_event["after"],message=message,
        run_id=context["run_id"])
    return validate_reservation_binding(plan,snapshot,reservation,head,event,now=now)

def candidate_claim(previous, *, binding, nonce, now=None):
    """Construct the next metadata snapshot, not publish it."""
    candidate=claim_batch(previous,binding=binding,nonce=nonce,now=now)
    verify_extension(previous,candidate,previous_commit=binding["reservation_commit"])
    return candidate

def verify_claim_readback(*, before, after, binding, nonce, now=None):
    """Validate the exact claim transition and binding, not authorize inference."""
    old_head,previous=before
    head,state=after
    require(old_head==binding["reservation_commit"] and head!=old_head
            and isinstance(head,str) and HEX.fullmatch(head),"academic_claim_head")
    require(verify_extension(previous,state,previous_commit=old_head)==digest(encode(state)),
            "academic_claim_transition")
    require(len(previous["batches"])==len(state["batches"]),"academic_claim_transition")
    batch=state["batches"][-1]
    require("claim" in batch and "result" not in batch,"academic_claim_missing")
    claim=batch["claim"]
    require(batch["plan_hash"]==binding["plan_sha256"]
            and claim["run_id"]==binding["run_id"]
            and claim["activation_sha"]==binding["activation_sha"]
            and claim["reservation_commit"]==old_head and claim["nonce"]==nonce,
            "academic_claim_binding")
    current=datetime.now(timezone.utc) if now is None else utc(now)
    require(utc(claim["claimed_at"])<=current<utc(batch["expires_at"]),
            "academic_claim_expired")
    return {**binding,"claim_commit":head,"state_sha256":digest(encode(state)),
            "execution_authorized":False}
