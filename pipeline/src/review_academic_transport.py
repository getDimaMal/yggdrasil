"""Bounded exact-pilot transport and normalized accounting.

The offline rehearsal cannot invoke a real subprocess. The separate
production runner must verify owner approval and consume a durable claim
before using the internal batch algorithm and real transport.
"""
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import json
import math
import time

from review_academic_plan import candidate_plan, MINUTE_TOKENS, DAILY_TOKENS, RESERVED_TOKENS
from review_adapters import ValidationError, encode, normalize, failure, FAILURES, digest
from review_ledger import Ledger, require, utc
from review_transport import _bounded_post, TOTAL_SECONDS

# Conservative spacing from completion, not start, avoids overlapping
# provider rolling windows even when the prior request takes time.
SPACING_SECONDS = 61
MAX_BATCH_SECONDS = 1100
MAX_REQUESTS = 8

def exact_plan(plan, prepared):
    expected=candidate_plan(prepared,activation_id=plan["activation_id"],
        approval_ref=plan["approval_ref"],revision=plan["revision"],
        expires_at=plan["expires_at"],rights_ref=plan["rights_ref"])
    require(encode(expected)==encode(plan),"academic_plan_binding")
    require(plan["provider_budgets"]=={"groq":{"requests":MAX_REQUESTS,"tokens":RESERVED_TOKENS}}
        and RESERVED_TOKENS<=DAILY_TOKENS
        and all(a["reserved_tokens"]<=MINUTE_TOKENS for a in plan["attempts"]),
        "academic_transport_budget")

def _run_batch(plan, prepared, binding, ledger_path, *, post, clock, sleep, mode="academic_offline_rehearsal"):
    require(mode in ("academic_offline_rehearsal","academic_live"),"academic_execution_mode")
    """Internal sequential executor; caller must first consume a fresh claim.

    The cross-run reservation holds the entire batch even if this process
    disappears. The local ledger is exclusive and never resumed for sends.
    The post callback is supplied only by the trusted entrypoint.
    """
    prepared=tuple(prepared)
    exact_plan(plan,prepared)
    require(binding["plan_sha256"]==digest(encode(plan)),"academic_transport_binding")
    by_hash={p.identity["request_sha256"]:p for p in prepared}
    ordered=[by_hash[a["identity"]["request_sha256"]] for a in plan["attempts"]]
    ledger=Ledger(ledger_path,plan,initialize=True)
    start=clock()
    require(math.isfinite(start),"academic_clock")
    last=start
    deadline=start+MAX_BATCH_SECONDS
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
            sleep(SPACING_SECONDS)
            after=clock()
            if not math.isfinite(after) or after<now+SPACING_SECONDS:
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
            r=normalize(p,raw)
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
    require(len(records)==MAX_REQUESTS,"academic_result_coverage")
    return {"mode":mode,"binding":binding,"records":records,
            "ledger":ledger.snapshot(),"canonical_changes":0}

def rehearse_transport(plan,prepared,binding,ledger_path,*,fault=None):
    """Hardcoded fake curl subprocess, no external callbacks or network."""
    require(fault in (None,"unavailable","unknown","invalid_response","overrun","short_wait"),
            "academic_fixture_fault")
    prepared=tuple(prepared)
    exact_plan(plan,prepared)
    calls=[]
    waits=[]
    simulated=[0.0]
    def sleep(seconds):
        waits.append(seconds)
        simulated[0]+=seconds if fault!="short_wait" else seconds-1
    def fixture(args,**kw):
        if "--version" in args:
            return SimpleNamespace(returncode=0,stdout=b"curl 8.4.0")
        raw=Path(args[args.index("--data-binary")+1][1:]).read_bytes()
        p=next(p for p in prepared if p.body==raw and p.provider.endpoint==args[-1])
        require(args[-1]=="https://api.groq.com/openai/v1/chat/completions","academic_fixture_endpoint")
        calls.append(p.identity["request_sha256"])
        simulated[0]+=2
        if fault=="unavailable":
            return SimpleNamespace(returncode=0,stdout=b"429")
        if fault=="unknown":
            return SimpleNamespace(returncode=28,stdout=b"")
        out=Path(args[args.index("--output")+1])
        n=100000 if fault=="overrun" else 10
        decision={"relation":"equivalent","grade_comparison":"same_or_overlapping",
                  "rationale":"OFFLINE FIXTURE ONLY; not a scientific conclusion.",
                  "wa_components":["fixture"],"va_components":["fixture"],
                  "evidence_ids":list(p.primary_ids)}
        out.write_bytes(b"invalid" if fault=="invalid_response" else encode({
            "model":p.provider.model,"choices":[{"finish_reason":"stop",
            "message":{"content":json.dumps(decision)}}],
            "usage":{"prompt_tokens":n,"completion_tokens":20,"total_tokens":n+20}}))
        return SimpleNamespace(returncode=0,stdout=b"200")
    result=_run_batch(plan,prepared,binding,ledger_path,
        post=lambda p:_bounded_post(p,"fixture-only-not-a-real-key",run=fixture),
        clock=lambda:simulated[0],sleep=sleep)
    return result,{"fixture_calls":len(calls),"waits":waits,"simulated_elapsed_seconds":simulated[0],
                   "provider_calls":0,"execution_authorized":False}
