"""Owner approval, runtime context and durable claim validation.

Metadata checks are not independent attestation or execution authority.
"""
from datetime import datetime, timezone
import json

from auditor.models.journal import BATCH_PLAN_SCHEMA, BATCH_PLAN_VERSION
from auditor.models.integrity import digest, encode, HEX, ID, require, utc
from auditor.models.context import ExecutionTrust, ExecutionContext
from auditor.models.infrastructure import WorkflowIdentity
from auditor.models.approval import OWNER_APPROVAL_SCHEMA as SCHEMA, validate_owner_approval_schema
from auditor.services.planning import experiment_plan, index_state, claim_batch, verify_transition
from auditor.manifests import verify_profile
from auditor.adapters.github import validate_observation, verify_runner_context

EVENT_FIELDS = {"repository", "ref", "actor", "event_name", "run_attempt",
                "before", "after", "message", "run_id"}

def activation_message(plan, reservation_commit):
    return "Authorize auditor batch " + plan["activation_id"] + " " + \
           digest(encode(plan)) + " " + reservation_commit

def validate_reservation_binding(plan, journal_snapshot, reservation_commit,
                                 activation_sha, event, *, identity, experiment, now=None,
                                  single_branch=False):
    """Validate metadata binding only; never an execution authorization.

    Inputs representing the event and snapshot must originate from trusted
    runtime/controller readers in production, not editable workflow inputs.
    """
    require(type(identity) is WorkflowIdentity, "execution_identity_missing")
    require(isinstance(event, dict) and set(event) == EVENT_FIELDS, "gate_event")
    require(all(isinstance(s, str) and HEX.fullmatch(s) for s in
                (reservation_commit, activation_sha, plan["revision"])), "gate_sha")
    require(isinstance(event["run_id"], str) and event["run_id"].isascii()
            and event["run_id"].isdigit() and 0 < len(event["run_id"]) <= 24
            and event["run_id"][0] != "0", "gate_run_id")
    require(event["repository"] == identity.repository and event["ref"] == identity.ref
            and event["actor"] == identity.actor and event["event_name"] == "push"
            and type(event["run_attempt"]) is int and event["run_attempt"] == 1,
            "gate_event")
    parent = reservation_commit if single_branch else plan["revision"]
    require(event["before"] == parent and event["after"] == activation_sha
            and activation_sha != plan["revision"]
            and (not single_branch or (reservation_commit != plan["revision"]
                                      and activation_sha != reservation_commit)), "gate_revision")
    require(event["message"] == activation_message(plan, reservation_commit),
            "gate_message")
    head, state = journal_snapshot
    require(head == reservation_commit, "gate_journal_head")
    index_state(state,experiment=experiment)
    require(bool(state["batches"]), "gate_unreserved")
    b = state["batches"][-1]
    require("claim" not in b and "closure" not in b, "claim_already_consumed")
    require(b["plan_sha256"] == digest(encode(plan))
            and b["activation_id"] == plan["activation_id"]
            and b["revision"] == plan["revision"]
            and b["expires_at"] == plan["expires_at"]
            and encode(b["attempts"]) == encode(plan["attempts"]),
            "gate_reservation_binding")
    now = datetime.now(timezone.utc) if now is None else utc(now)
    require(utc(b["reserved_at"]) <= now < utc(plan["expires_at"]), "gate_expiry")
    return {"run_id":event["run_id"], "activation_sha":activation_sha,
            "reservation_commit":reservation_commit, "plan_sha256":digest(encode(plan))}

def validate_mock_gate(plan, prepared, journal_snapshot, reservation_commit,
                  activation_sha, event, *, identity=None, experiment, now=None):
    """Synthetic-only execution boundary; not an academic authorization."""
    binding = validate_reservation_binding(plan, journal_snapshot, reservation_commit,
                                           activation_sha, event, now=now, identity=identity,experiment=experiment)
    # The only executable scope at present is a regenerated synthetic mock.
    require(plan["scope"] == "synthetic", "live_execution_disabled")
    require(0 < len(prepared) <= len(experiment.validators()), "gate_batch_size")
    for p in prepared:
        require(p == experiment.prepare_synthetic(p.validator.id), "gate_prepared")
    expected = sorted((p.identity for p in prepared), key=lambda i:i["request_sha256"])
    require(encode(expected) == encode([a["identity"] for a in plan["attempts"]]),
            "gate_request_set")
    return binding

def validate_approval(record,*,identity,experiment,now=None):
    """Validate a reviewed approval record; no storage or execution authority."""
    profile=experiment.profile
    policy=profile.policy
    require(type(identity) is WorkflowIdentity, "execution_identity_missing")
    validate_owner_approval_schema(record, expected_profile_blob=profile.profile_blob)
    require(record["owner"] == identity.actor, "owner_approval")
    require(all(isinstance(record[k],str) and ID.fullmatch(record[k])
        and not any(x in record[k].lower() for x in ("fixture","not-authorized","rehearsal","offline"))
        for k in ("activation_id","rights_ref","account_ref","environment_ref")),
        "owner_approval_reference")
    require(isinstance(record["revision"],str) and HEX.fullmatch(record["revision"]),
            "owner_approval_revision")
    current=datetime.now(timezone.utc) if now is None else utc(now)
    approved,expiry=utc(record["approved_at"]),utc(record["expires_at"])
    require(approved<=current<expiry and 0<(expiry-approved).total_seconds()<=policy.max_approval_seconds,
            "owner_approval_window")
    require(all(type(record[k]) is int for k in ("paid_budget","requests","reserved_tokens",
        "minute_tokens","daily_tokens_available","daily_requests_available"))
        and record["paid_budget"]==policy.paid_budget and record["requests"]==policy.max_requests
        and record["reserved_tokens"]==policy.reserved_tokens and record["minute_tokens"]==policy.minute_tokens
        and policy.reserved_tokens<=record["daily_tokens_available"]<=policy.daily_tokens
        and policy.max_requests<=record["daily_requests_available"]<=policy.max_daily_requests
        and record["exclusive_account_window"] is True and record["public_subset_only"] is True
        and record["publish_normalized_results"] is True,
        "owner_approval_budget")
    return record

def plan_from_approval(record,*,identity,experiment,now=None):
    policy=experiment.profile.policy
    validate_approval(record,identity=identity,now=now,experiment=experiment)
    _,attempts=experiment.receipt_contexts()
    # Bind the complete validated current record, including its schema/version.
    return {"schema":BATCH_PLAN_SCHEMA,"version":BATCH_PLAN_VERSION,"activation_id":record["activation_id"],
        "approval_ref":"owner-approval-"+digest(encode(record)),"rights_ref":record["rights_ref"],
        "revision":record["revision"],"expires_at":utc(record["expires_at"]).isoformat(),
        "paid_budget":policy.paid_budget,"scope":experiment.profile.scope,
        "provider_budgets":{policy.provider_id:{"requests":policy.max_requests,"tokens":policy.reserved_tokens}},
        "attempts":attempts}

def live_activation(record,reservation_commit,*,identity,experiment,now=None):
    require(isinstance(reservation_commit,str) and HEX.fullmatch(reservation_commit),
            "academic_reservation_head")
    return encode({"approval":record,"plan":plan_from_approval(record,identity=identity,now=now,experiment=experiment),
                   "reservation_commit":reservation_commit})

def validate_activation_record(config, reservation_commit, batch, *, identity, experiment):
    """Check durable activation bytes against the exact reserved plan at reservation time."""
    require(isinstance(config, bytes) and 0 < len(config) <= MAX_CONFIG_BYTES,
            "academic_activation_config")
    try:
        obj = json.loads(config)
    except (ValueError, UnicodeError):
        require(False, "academic_activation_config")
    require(isinstance(obj, dict) and set(obj) == {"approval", "plan", "reservation_commit"},
            "academic_activation_config")
    plan = plan_from_approval(obj["approval"], identity=identity, experiment=experiment,
                              now=batch["reserved_at"])
    require(config == live_activation(obj["approval"], reservation_commit,
                                      identity=identity, experiment=experiment,
                                      now=batch["reserved_at"]), "academic_activation_config")
    require(digest(encode(plan)) == batch["plan_sha256"]
            and plan["revision"] == batch["revision"]
            and plan["activation_id"] == batch["activation_id"]
            and plan["expires_at"] == batch["expires_at"]
            and encode(plan["attempts"]) == encode(batch["attempts"]),
            "gate_reservation_binding")
    return activation_message(plan, reservation_commit)


def require_reviewed_profile(experiment, deployment):
    """Match externally supplied anchors, never infer authority from a manifest."""
    require(type(deployment) is ExecutionTrust, "deployment_trust")
    require(experiment.profile.profile_blob == deployment.profile_blob,
            "execution_profile_pin")
    verify_profile(experiment.profile, deployment.profile_blob)
    require({v.provider.credential_ref for v in experiment.profile.validators}
            == {deployment.credential_ref}, "execution_credential_binding")


MAX_CONFIG_BYTES = 32_768

def mock_activation(plan, reservation_commit):
    require(isinstance(reservation_commit,str) and HEX.fullmatch(reservation_commit),
            "academic_reservation_head")
    return encode({"plan":plan,"reservation_commit":reservation_commit})

def verify_activation(*, plan, prepared, snapshot, config, env, raw_event,
                      head, parents, message, changes, identity, experiment, deployment, now=None, approval=None, single_branch=False):
    """Validate immutable activation metadata, not an attestation or grant.

    Activation must add only a canonical metadata file to a previously
    reviewed revision. It cannot change Python, workflow or source inputs.
    Raw Git facts must come from the checked-out object, not user input.
    """
    require_reviewed_profile(experiment, deployment)
    prepared=tuple(prepared)
    expected=experiment_plan(prepared, activation_id=plan["activation_id"],
        approval_ref=plan["approval_ref"], revision=plan["revision"],
        expires_at=plan["expires_at"], rights_ref=plan["rights_ref"],experiment=experiment)
    require(encode(plan)==encode(expected),"academic_plan_binding")
    reservation=snapshot[0]
    if approval is None:
        expected_config=mock_activation(plan,reservation)
    else:
        require(encode(plan)==encode(plan_from_approval(approval,identity=identity,now=now,experiment=experiment)),"owner_approval_plan")
        expected_config=live_activation(approval,reservation,identity=identity,now=now,experiment=experiment)
    require(isinstance(config,bytes) and len(config)<=MAX_CONFIG_BYTES
            and config==expected_config,"academic_activation_config")
    require(changes==["A\t"+identity.activation_path] and env.get("GITHUB_JOB")==identity.job_key,
            "academic_activation_tree")
    context=verify_runner_context(env,raw_event,head=head,parents=parents,message=message,
        expected_message=activation_message(plan,reservation),expected_workflow=identity.workflow,identity=identity,deployment=deployment)
    event=dict(repository=env["GITHUB_REPOSITORY"],ref=env["GITHUB_REF"],
        actor=env["GITHUB_ACTOR"],event_name="push",run_attempt=1,
        before=raw_event["before"],after=raw_event["after"],message=message,
        run_id=context["run_id"])
    return validate_reservation_binding(plan,snapshot,reservation,head,event,identity=identity,now=now,
                                        experiment=experiment,single_branch=single_branch)

def build_claim(previous, *, binding, nonce, experiment, now=None):
    """Construct the next metadata snapshot, not publish it."""
    candidate=claim_batch(previous,binding=binding,nonce=nonce,now=now,experiment=experiment)
    verify_transition(previous,candidate,previous_commit=binding["reservation_commit"],experiment=experiment)
    return candidate

def verify_claim_readback(*, before, after, binding, nonce, experiment, now=None, observed_required=False, identity=None):
    """Validate the exact claim transition and binding, not authorize inference."""
    old_head,previous=before
    head,state=after
    require(old_head==binding["reservation_commit"] and head!=old_head
            and isinstance(head,str) and HEX.fullmatch(head),"academic_claim_head")
    require(verify_transition(previous,state,previous_commit=old_head,experiment=experiment)==digest(encode(state)),
            "academic_claim_transition")
    require(len(previous["batches"])==len(state["batches"]),"academic_claim_transition")
    batch=state["batches"][-1]
    require("claim" in batch and "result" not in batch and "closure" not in batch,
            "academic_claim_missing")
    claim=batch["claim"]
    require(batch["plan_sha256"]==binding["plan_sha256"]
            and claim["run_id"]==binding["run_id"]
            and claim["activation_sha"]==binding["activation_sha"]
            and claim["reservation_commit"]==old_head and claim["nonce"]==nonce,
            "academic_claim_binding")
    if observed_required or "observation" in claim:
        validate_observation(claim.get("observation"), run_id=binding["run_id"],
                             activation_sha=binding["activation_sha"], phase="claim", identity=identity)
    current=datetime.now(timezone.utc) if now is None else utc(now)
    require(utc(claim["claimed_at"])<=current<utc(batch["expires_at"]),
            "academic_claim_expired")
    return {**binding,"claim_commit":head,"state_sha256":digest(encode(state)),
            "execution_authorized":False}


def require_execution_context(context, store):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require(store.configuration == context.journal, "execution_storage_binding")
    return context
