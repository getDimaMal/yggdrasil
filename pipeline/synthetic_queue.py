"""Versioned synthetic task queue, with durable state and fail-closed dispatch.

Mock only in this milestone. The state branch is independent of prior pilots.
No source data, API credentials, provider calls or canonical graph mutations.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from ai_analytical_auditor import encode, validate
from attempt_journal import QueueError, digest
from git_checkpoint import GitCheckpoint, CheckpointError
from llm_providers import GroqProvider, ProviderError, GROQ_MODEL, GROQ_MAX_OUTPUT

PROTOCOL = "synthetic-queue-v1"
SOURCE = "synthetic-only"
STATE_REF = "refs/heads/state/auditor-queue-mock-v1"
MAX_BATCH = 2

# Locally authored examples; order and contents form the immutable v1 manifest.
FIXTURES = (
    ("fractions", "Add fractions with equal denominators.",
     "Compute the sum of two fractions having the same denominator.", "equivalent"),
    ("triangle", "Calculate triangle area and perimeter from supplied dimensions.",
     "Calculate triangle area from its base and height.", "wa_broader"),
    ("median", "Find the median of a numeric data set.",
     "Identify pairs of perpendicular lines.", "unrelated"),
)

def manifest():
    tasks=[]
    for name,a,b,expected in FIXTURES:
        ident=PROTOCOL+":"+name
        def side(s,text):
            return {"requirement":{"id":ident+":"+s,"code":"SYNTHETIC","grades":"6",
                "description":text},"ancestors_by_distance":[]}
        tasks.append({"task_id":ident,"payload":{"washington":side("a",a),
                     "virginia":side("b",b)},"expected_relation":expected})
    return {"version":PROTOCOL,"source":SOURCE,"tasks":tasks}

MANIFEST_SHA=digest(manifest())

def now():
    return datetime.now(timezone.utc)

class MockProvider(GroqProvider):
    name="mock"
    def complete(self, body, key):
        payload=json.loads(body["messages"][1]["content"])
        for task in manifest()["tasks"]:
            if payload==task["payload"]:
                return {"relation":task["expected_relation"],"grade_comparison":"same_or_overlapping",
                    "rationale":"Mock fixture classification, not an independent analysis.",
                    "wa_components":["synthetic example"],"va_components":["synthetic example"],
                    "evidence_ids":[s["requirement"]["id"] for s in payload.values()]},{
                    "input_tokens":500,"output_tokens":200,"total_tokens":700,"elapsed_ms":1,
                    "quota_headers":{"x-ratelimit-remaining-requests":50,
                                     "x-ratelimit-remaining-tokens":20000}}
        raise ValueError("unknown_fixture")

def prepare(provider):
    if provider.name!="mock" or provider.model!=GROQ_MODEL:
        raise ValueError("mock_only")
    result={}
    for t in manifest()["tasks"]:
        body=provider.prepare(t["payload"])
        request_sha=hashlib.sha256(encode(body)).hexdigest()
        budget=len(encode(body))+GROQ_MAX_OUTPUT
        if budget>6000:
            raise ValueError("request_budget_limit")
        result[t["task_id"]]={**t,"body":body,"reservation":budget,
            "identity":{"task_id":t["task_id"],"source_sha256":MANIFEST_SHA,
                "protocol":PROTOCOL,"provider":"mock","model":GROQ_MODEL,
                "request_sha256":request_sha}}
    return result

QUOTA_FIELDS={"x-ratelimit-remaining-requests","x-ratelimit-remaining-tokens"}
USAGE_FIELDS={"input_tokens","output_tokens","total_tokens","elapsed_ms"}

def normalized_result(decision,meta,task):
    validate(decision,task["payload"])
    usage={k:meta[k] for k in USAGE_FIELDS}
    if (any(type(v) is not int or v<0 for v in usage.values()) or
            usage["total_tokens"]!=usage["input_tokens"]+usage["output_tokens"]):
        raise ValueError("invalid_usage")
    q=meta.get("quota_headers",{})
    quota={k:q.get(k) for k in QUOTA_FIELDS}
    if any(v is not None and (type(v) is not int or v<0) for v in quota.values()):
        raise ValueError("invalid_quota")
    return {"decision":decision,"usage":usage,"quota":quota,
            "expected_relation_match":decision["relation"]==task["expected_relation"]}

class QueueCheckpoint(GitCheckpoint):
    state_ref=STATE_REF
    provider_name="mock"
    reservation_limits={"max_daily_calls":10,"max_daily_tokens":50000,
                        "max_minute_calls":4,"max_minute_tokens":20000}

    def prepare_tasks(self,provider):
        return prepare(provider)

    def __init__(self,root,remote,provider,*,allow_initialize=False):
        self.tasks=self.prepare_tasks(provider)
        super().__init__(root,remote,allow_initialize=allow_initialize)

    def select(self):
        return choose(self.journal.snapshot()["attempts"],self.tasks)

    def validate_snapshot(self,snapshot):
        records=snapshot["attempts"]
        seen=set()
        for r in records:
            ident=r["task_id"]
            t=self.tasks.get(ident)
            if (not t or ident in seen or r["identity"]!=t["identity"] or
                    r["attempt_id"]!=digest(t["identity"]) or r["provider"]!=self.provider_name or
                    r["request_sha256"]!=t["identity"]["request_sha256"] or
                    r["token_reservation"]!=t["reservation"]):
                raise CheckpointError("invalid_manifest_identity")
            seen.add(ident)
            if r["state"]=="provisional":
                result=r["result"]
                if not isinstance(result,dict):
                    raise CheckpointError("missing_result")
                expected=normalized_result(result["decision"],{
                    **result["usage"],"quota_headers":result["quota"]},t)
                if expected!=result or r["actual_tokens"]!=result["usage"]["total_tokens"]:
                    raise CheckpointError("invalid_persisted_result")
            elif r["state"] not in ("leased","unknown_outcome","quota_pause","failed_terminal") or r["result"] is not None:
                raise CheckpointError("invalid_state")

def choose(records,tasks):
    """A durable unresolved attempt pauses the whole pilot; no automatic retry."""
    if any(r["state"]!="provisional" for r in records):
        return None,"paused_unresolved"
    pending=[t for k,t in tasks.items() if k not in {r["task_id"] for r in records}]
    if not pending:
        return None,"completed"
    if records:
        latest=max(records,key=lambda r:r["finished_at"])
        q=latest["result"]["quota"]
        if q["x-ratelimit-remaining-requests"]==0:
            return None,"paused_provider_quota"
        remaining=q["x-ratelimit-remaining-tokens"]
        if remaining is not None and remaining<pending[0]["reservation"]:
            return None,"paused_provider_quota"
    return pending[0],"pending"

def summarize(cp,calls,status):
    records=cp.journal.snapshot()["attempts"]
    return {"manifest_sha256":MANIFEST_SHA,"total_tasks":len(cp.tasks),
        "completed":sum(r["state"]=="provisional" for r in records),
        "pending":len(cp.tasks)-len(records),
        "held":sum(r["state"]!="provisional" for r in records),
        "provider_calls":calls if cp.provider_name=="groq" else 0,
        "mock_calls":calls if cp.provider_name=="mock" else 0,"status":status,
        "accepted_labels":0,"main_graph_modified":False,"real_source_sent":False}

def execute(root,remote,provider,*,limit=MAX_BATCH,initialize=False,verify_only=False,
            checkpoint_class=QueueCheckpoint,key="mock"):
    if type(limit) is not int or not 1<=limit<=MAX_BATCH:
        raise ValueError("batch_limit")
    if provider.name!=checkpoint_class.provider_name:
        raise ValueError("checkpoint_provider_mismatch")
    if provider.name=="groq" and not verify_only and (not key or key=="mock"):
        raise ValueError("missing_live_key")
    root=Path(root)
    calls=0
    for i in range(limit+1):
        cp=checkpoint_class(root/("before-"+str(i)),remote,provider,
                           allow_initialize=initialize and i==0 and not verify_only)
        try:
            task,status=cp.select()
            if verify_only or task is None or i==limit:
                return summarize(cp,calls,"batch_limit" if task and i==limit else status)
            try:
                attempt=cp.journal.reserve(**task["identity"],
                    token_reservation=task["reservation"],now=now(),
                    **cp.reservation_limits)
            except QueueError as exc:
                if str(exc)=="quota_pause":
                    return summarize(cp,calls,"paused_local_quota")
                raise
            cp.publish("Reserve synthetic queue task "+task["task_id"])
        finally:
            cp.close()
        calls+=1
        try:
            decision,meta=provider.complete(task["body"],key)
            result=normalized_result(decision,meta,task)
            state,error="provisional",None
        except Exception as exc:
            result=None
            if isinstance(exc,ProviderError) and str(exc)=="quota_pause_429":
                state,error="quota_pause","quota_pause_429"
            else:
                state,error="unknown_outcome","provider_or_validation_failed"
        cp=checkpoint_class(root/("after-"+str(i)),remote,provider)
        try:
            matching=[r for r in cp.journal.snapshot()["attempts"] if r["attempt_id"]==attempt]
            if len(matching)!=1 or matching[0]["state"]!="leased":
                raise CheckpointError("lease_changed")
            cp.journal.finish(attempt,state=state,now=now(),result=result,
                actual_tokens=result["usage"]["total_tokens"] if result else None,error_code=error)
            cp.publish("Finish synthetic queue task "+task["task_id"])
        finally:
            cp.close()
    raise AssertionError("unreachable")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--remote",required=True)
    p.add_argument("--limit",type=int,default=MAX_BATCH)
    p.add_argument("--initialize",action="store_true")
    p.add_argument("--verify-only",action="store_true")
    a=p.parse_args()
    print(json.dumps(execute(a.root,a.remote,MockProvider(),limit=a.limit,
        initialize=a.initialize,verify_only=a.verify_only),sort_keys=True))

if __name__=="__main__":
    main()
