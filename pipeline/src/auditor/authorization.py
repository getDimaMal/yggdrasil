"""Owner approval, runtime context and durable claim validation.

Historical pilot identifiers are retained exactly for receipt provenance.
Metadata checks are not independent attestation or execution authority.
"""
from datetime import datetime, timezone

from auditor.adapters import LEGACY_VALIDATORS, digest, encode, prepare_synthetic
from auditor.planning import (RESERVED_TOKENS, MINUTE_TOKENS, DAILY_TOKENS,
    candidate_plan, frozen_receipt_views)
from auditor.journal import index, claim_batch, verify_extension
from auditor.ledger import HEX, ID, require, utc

REPOSITORY = "getDimaMal/yggdrasil"
BRANCH = "refs/heads/feature/ai-auditor/ygg-046-multi-agent-validation"
ACTOR = "getDimaMal"
EVENT_FIELDS = {"repository", "ref", "actor", "event_name", "run_attempt",
                "before", "after", "message", "run_id"}

def activation_message(plan, reservation_commit):
    return "Authorize auditor batch " + plan["activation_id"] + " " + \
           digest(encode(plan)) + " " + reservation_commit

def validate_reservation_binding(plan, journal_snapshot, reservation_commit,
                                 activation_sha, event, *, now=None):
    """Validate metadata binding only; never an execution authorization.

    Inputs representing the event and snapshot must originate from trusted
    runtime/controller readers in production, not editable workflow inputs.
    """
    require(isinstance(event, dict) and set(event) == EVENT_FIELDS, "gate_event")
    require(all(isinstance(s, str) and HEX.fullmatch(s) for s in
                (reservation_commit, activation_sha, plan["revision"])), "gate_sha")
    require(isinstance(event["run_id"], str) and event["run_id"].isascii()
            and event["run_id"].isdigit() and 0 < len(event["run_id"]) <= 24
            and event["run_id"][0] != "0", "gate_run_id")
    require(event["repository"] == REPOSITORY and event["ref"] == BRANCH
            and event["actor"] == ACTOR and event["event_name"] == "push"
            and type(event["run_attempt"]) is int and event["run_attempt"] == 1,
            "gate_event")
    require(event["before"] == plan["revision"] and event["after"] == activation_sha
            and activation_sha != plan["revision"], "gate_revision")
    require(event["message"] == activation_message(plan, reservation_commit),
            "gate_message")
    head, state = journal_snapshot
    require(head == reservation_commit, "gate_journal_head")
    index(state)
    require(bool(state["batches"]), "gate_unreserved")
    b = state["batches"][-1]
    require("claim" not in b, "claim_already_consumed")
    require(b["plan_hash"] == digest(encode(plan))
            and b["activation_id"] == plan["activation_id"]
            and b["revision"] == plan["revision"]
            and b["expires_at"] == plan["expires_at"]
            and encode(b["attempts"]) == encode(plan["attempts"]),
            "gate_reservation_binding")
    now = datetime.now(timezone.utc) if now is None else utc(now)
    require(utc(b["reserved_at"]) <= now < utc(plan["expires_at"]), "gate_expiry")
    return {"run_id":event["run_id"], "activation_sha":activation_sha,
            "reservation_commit":reservation_commit, "plan_sha256":digest(encode(plan))}

def validate_gate(plan, prepared, journal_snapshot, reservation_commit,
                  activation_sha, event, *, now=None):
    """Synthetic-only execution boundary; not an academic authorization."""
    binding = validate_reservation_binding(plan, journal_snapshot, reservation_commit,
                                           activation_sha, event, now=now)
    # The only executable scope at present is a regenerated synthetic mock.
    require(plan["scope"] == "synthetic", "live_execution_disabled")
    require(0 < len(prepared) <= len(LEGACY_VALIDATORS), "gate_batch_size")
    for p in prepared:
        require(p == prepare_synthetic(p.validator.id), "gate_prepared")
    expected = sorted((p.identity for p in prepared), key=lambda i:i["request_sha256"])
    require(encode(expected) == encode([a["identity"] for a in plan["attempts"]]),
            "gate_request_set")
    return binding

SCHEMA="yggdrasil-ygg046-owner-approval-v1"
FIELDS={"schema","activation_id","revision","approved_at","expires_at","owner",
        "rights_ref","account_ref","environment_ref","paid_budget","requests",
        "reserved_tokens","minute_tokens","daily_tokens_available",
        "daily_requests_available","exclusive_account_window","public_subset_only","publish_normalized_results"}

def validate_approval(record,*,now=None):
    require(isinstance(record,dict) and set(record)==FIELDS
        and record["schema"]==SCHEMA and record["owner"]=="getDimaMal","owner_approval")
    require(all(isinstance(record[k],str) and ID.fullmatch(record[k])
        and not any(x in record[k].lower() for x in ("fixture","not-authorized","rehearsal","offline"))
        for k in ("activation_id","rights_ref","account_ref","environment_ref")),
        "owner_approval_reference")
    require(isinstance(record["revision"],str) and HEX.fullmatch(record["revision"]),
            "owner_approval_revision")
    current=datetime.now(timezone.utc) if now is None else utc(now)
    approved,expiry=utc(record["approved_at"]),utc(record["expires_at"])
    require(approved<=current<expiry and 0<(expiry-approved).total_seconds()<=3600,
            "owner_approval_window")
    require(all(type(record[k]) is int for k in ("paid_budget","requests","reserved_tokens",
        "minute_tokens","daily_tokens_available","daily_requests_available"))
        and record["paid_budget"]==0 and record["requests"]==8
        and record["reserved_tokens"]==RESERVED_TOKENS and record["minute_tokens"]==MINUTE_TOKENS
        and RESERVED_TOKENS<=record["daily_tokens_available"]<=DAILY_TOKENS
        and 8<=record["daily_requests_available"]<=1000
        and record["exclusive_account_window"] is True and record["public_subset_only"] is True
        and record["publish_normalized_results"] is True,
        "owner_approval_budget")
    return record

def plan_from_approval(record,*,now=None):
    validate_approval(record,now=now)
    _,attempts=frozen_receipt_views()
    return {"schema":"yggdrasil-batch-reservation-v1","activation_id":record["activation_id"],
        "approval_ref":"owner-approval-"+digest(encode(record)),"rights_ref":record["rights_ref"],
        "revision":record["revision"],"expires_at":utc(record["expires_at"]).isoformat(),
        "paid_budget":0,"scope":"frozen_wa_va",
        "provider_budgets":{"groq":{"requests":8,"tokens":RESERVED_TOKENS}},
        "attempts":attempts}

def live_config(record,reservation_commit,*,now=None):
    require(isinstance(reservation_commit,str) and HEX.fullmatch(reservation_commit),
            "academic_reservation_head")
    return encode({"approval":record,"plan":plan_from_approval(record,now=now),
                   "reservation_commit":reservation_commit})

SECRET_NAMES = ("GROQ_API_KEY", "OPENROUTER_API_KEY", "GH_TOKEN", "GITHUB_TOKEN")
MAX_EVENT_BYTES = 2_000_000

def verify_context(env, event, *, head, parents, message, expected_message, expected_workflow):
    """Cross-check Actions context and checked-out Git objects.

    This is a consistency check inside a reviewed workflow, not independent
    cryptographic runner attestation. Never accept caller metadata as
    authority for a real API request.
    """
    require(env.get("GITHUB_ACTIONS") == "true"
            and env.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and env.get("GITHUB_REPOSITORY") == REPOSITORY
            and env.get("GITHUB_REF") == BRANCH
            and env.get("GITHUB_EVENT_NAME") == "push"
            and env.get("GITHUB_ACTOR") == ACTOR
            and env.get("GITHUB_TRIGGERING_ACTOR") == ACTOR
            and env.get("GITHUB_RUN_ATTEMPT") == "1"
            and env.get("GITHUB_WORKFLOW_REF") == expected_workflow, "runtime_context")
    run = env.get("GITHUB_RUN_ID", "")
    require(isinstance(run,str) and run.isascii() and run.isdigit()
            and 0 < len(run) <= 24 and run[0] != "0", "runtime_run_id")
    require(not any(env.get(k) for k in SECRET_NAMES), "runtime_credential_environment")
    require(isinstance(event, dict) and event.get("ref") == BRANCH
            and event.get("repository",{}).get("full_name") == REPOSITORY
            and event.get("sender",{}).get("login") == ACTOR
            and all(event.get(k) is False for k in ("created","deleted","forced")),
            "runtime_event")
    before, after = event.get("before"), event.get("after")
    require(all(isinstance(s,str) and HEX.fullmatch(s) for s in (before,after,head))
            and before != after and after == head == env.get("GITHUB_SHA")
            and env.get("GITHUB_WORKFLOW_SHA") == head
            and parents == [before], "runtime_revision")
    commit = event.get("head_commit")
    require(isinstance(commit,dict) and commit.get("id") == head
            and commit.get("message") == message == expected_message, "runtime_message")
    return {"run_id":run,"revision":head,"parent_revision":before,
            "event":"push","first_attempt":True,"credentials_in_named_env":False}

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
