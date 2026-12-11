"""Sequential execution of the exact reviewed batch.

The caller must validate authorization and consume a fresh durable claim
before invoking the internal executor. No CLI, credentials or retry logic.
"""
from datetime import datetime, timezone
import math

from auditor.services.planning import candidate_plan
from auditor.models.contracts import ValidationError, FAILURES
from auditor.models.integrity import encode, digest, require, utc
from auditor.models.wire import failure
from auditor.storages.ledger import Ledger
from auditor.adapters.transport import TOTAL_SECONDS

# Conservative spacing from completion, not start, avoids overlapping
# provider rolling windows even when the prior request takes time.

def exact_plan(plan, prepared, *, experiment):
    policy=experiment.profile.policy
    expected=candidate_plan(prepared,activation_id=plan["activation_id"],
        approval_ref=plan["approval_ref"],revision=plan["revision"],
        expires_at=plan["expires_at"],rights_ref=plan["rights_ref"],experiment=experiment)
    require(encode(expected)==encode(plan),"academic_plan_binding")
    require(plan["provider_budgets"]=={policy.provider_id:{"requests":policy.max_requests,"tokens":policy.reserved_tokens}}
        and policy.reserved_tokens<=policy.daily_tokens
        and all(a["reserved_tokens"]<=policy.minute_tokens for a in plan["attempts"]),
        "academic_transport_budget")

def _run_batch(plan, prepared, binding, ledger_path, *, experiment, post, clock, sleep, mode="academic_offline_rehearsal"):
    """Internal sequential executor; caller must first consume a fresh claim.

    The cross-run reservation holds the entire batch even if this process
    disappears. The local ledger is exclusive and never resumed for sends.
    The post callback is supplied only by the trusted entrypoint.
    """
    require(mode in ("academic_offline_rehearsal","academic_live"),"academic_execution_mode")
    policy=experiment.profile.policy
    prepared=tuple(prepared)
    exact_plan(plan,prepared,experiment=experiment)
    require(binding["plan_sha256"]==digest(encode(plan)),"academic_transport_binding")
    by_hash={p.identity["request_sha256"]:p for p in prepared}
    ordered=[by_hash[a["identity"]["request_sha256"]] for a in plan["attempts"]]
    ledger=Ledger(ledger_path,plan,initialize=True)
    start=clock()
    require(math.isfinite(start),"academic_clock")
    last=start
    deadline=start+policy.max_batch_seconds
    records=[]
    stopped=False
    for i,p in enumerate(ordered):
        # No call if its worst-case transport duration would cross a deadline.
        # A skipped tail is held in the durable cross-run reservation.
        now=clock()
        if not math.isfinite(now) or now<last:
            stopped=True
            break
        if i:
            sleep(policy.spacing_seconds)
            after=clock()
            if not math.isfinite(after) or after<now+policy.spacing_seconds:
                stopped=True
                break
            now=after
        if now+TOTAL_SECONDS+10>deadline or (
            utc(plan["expires_at"])-datetime.now(timezone.utc)).total_seconds()<TOTAL_SECONDS+10:
            stopped=True
            break
        h=ledger.reserve(p)
        try:
            raw=post(p)
            r=experiment.normalize(p,raw)
        except ValidationError as exc:
            code=str(exc)
            r=failure(p,code if code in FAILURES-{"not_run"} else "transport_unknown_outcome")
        except Exception:
            r=failure(p,"transport_unknown_outcome")
        usage=r.get("usage")
        ledger.finish(h,status=r["status"],usage=usage,response_sha256=r.get("response_sha256"))
        records.append(r)
        receipt=next(x["receipt"] for x in ledger.snapshot() if x["request_sha256"]==h)
        last=clock()
        if r["status"]!="provisional" or receipt["reservation_exceeded"]:
            stopped=True
            break
    if stopped:
        records.extend(failure(p,"not_run") for p in ordered[len(records):])
    require(len(records)==policy.max_requests,"academic_result_coverage")
    return {"mode":mode,"binding":binding,"records":records,
            "ledger":ledger.snapshot(),"canonical_changes":0}
