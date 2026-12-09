"""Bounded synthetic end-to-end worker; no dataset input, no schedule.

Each run can submit at most one fixed task. A confirmed remote lease is a
precondition for submission. A crash or failed post-call push leaves the
durable lease unresolved, which blocks replay. No automatic reconciliation.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path

from ai_analytical_auditor import encode, validate
from attempt_journal import QueueError
from git_checkpoint import GitCheckpoint, CheckpointError
from llm_providers import GroqProvider, ProviderError, GROQ_MODEL, GROQ_MAX_OUTPUT

TASK = "synthetic-worker-v1:rectangle"
PROTOCOL = "synthetic-worker-v1"
EXPECTED = "wa_broader"
SOURCE = "synthetic-only"
PAYLOAD = {
    "washington": {"requirement": {"id":TASK+":a","code":"SYNTHETIC","grades":"6",
        "description":"Calculate both the area and perimeter of a rectangle from its length and width."},
        "ancestors_by_distance":[]},
    "virginia": {"requirement": {"id":TASK+":b","code":"SYNTHETIC","grades":"6",
        "description":"Calculate the area of a rectangle from its length and width."},
        "ancestors_by_distance":[]},
}

def now():
    return datetime.now(timezone.utc)

def prepare(provider):
    body=provider.prepare(PAYLOAD)
    request_sha=hashlib.sha256(encode(body)).hexdigest()
    reservation=len(encode(body))+GROQ_MAX_OUTPUT
    if reservation>6000:
        raise ValueError("pilot_budget_limit")
    return body,request_sha,reservation

class WorkerCheckpoint(GitCheckpoint):
    def __init__(self,root,remote,provider,*,allow_initialize=False):
        if provider.name not in ("mock","groq") or provider.model!=GROQ_MODEL:
            raise CheckpointError("unsupported_provider")
        self.provider=provider
        self.state_ref="refs/heads/state/auditor-worker-"+provider.name
        _,self.request_sha,self.reservation=prepare(provider)
        super().__init__(root,remote,allow_initialize=allow_initialize)

    def validate_snapshot(self,snapshot):
        attempts=snapshot["attempts"]
        if len(attempts)>1:
            raise CheckpointError("pilot_task_count_limit")
        for r in attempts:
            expected=dict(task_id=TASK,source_sha256=SOURCE,protocol=PROTOCOL,
                provider=self.provider.name,model=GROQ_MODEL,request_sha256=self.request_sha)
            if (r["identity"]!=expected or r["task_id"]!=TASK or
                    r["provider"]!=self.provider.name or
                    r["request_sha256"]!=self.request_sha or
                    r["token_reservation"]!=self.reservation):
                raise CheckpointError("unexpected_pilot_identity")
            if r["state"]=="provisional":
                result=r["result"]
                if not isinstance(result,dict) or set(result)!={"decision","usage","expected_relation_match"}:
                    raise CheckpointError("invalid_persisted_result")
                validate(result["decision"],PAYLOAD)
                usage=result["usage"]
                if (set(usage)!={"input_tokens","output_tokens","total_tokens","elapsed_ms"}
                        or any(type(v) is not int or v<0 for v in usage.values())
                        or usage["total_tokens"]!=r["actual_tokens"]
                        or usage["total_tokens"]!=usage["input_tokens"]+usage["output_tokens"]
                        or result["expected_relation_match"]!=(result["decision"]["relation"]==EXPECTED)):
                    raise CheckpointError("invalid_persisted_usage")
            elif r["result"] is not None or r["state"] not in (
                    "leased","unknown_outcome","failed_terminal","quota_pause"):
                raise CheckpointError("invalid_persisted_state")

def report(record, calls, *, skipped=False):
    return {"task_id":TASK,"provider":record["provider"],"state":record["state"],
        "provider_calls":calls,"skipped_existing":skipped,
        "expected_relation_match":record["result"]["expected_relation_match"] if record["result"] else None,
        "actual_tokens":record["actual_tokens"],"accepted_labels":0,
        "real_source_sent":False,"main_graph_modified":False}

def execute(root,remote,provider,key,*,initialize=False,verify_only=False):
    body,request_sha,reservation=prepare(provider)
    cp=WorkerCheckpoint(root/"before",remote,provider,
                        allow_initialize=initialize and not verify_only)
    try:
        records=cp.journal.snapshot()["attempts"]
        if records:
            return report(records[0],0,skipped=True)
        if verify_only:
            raise CheckpointError("expected_existing_task")
        if not key:
            raise ValueError("missing_provider_key")
        attempt=cp.journal.reserve(task_id=TASK,source_sha256=SOURCE,
            protocol=PROTOCOL,provider=provider.name,model=GROQ_MODEL,
            request_sha256=request_sha,token_reservation=reservation,now=now(),
            max_daily_calls=1,max_minute_calls=1,max_daily_tokens=6000,max_minute_tokens=6000)
        cp.publish("Reserve one synthetic worker task")
    finally:
        cp.close()
    # Never call the provider before successful confirmed push. Never retry.
    try:
        decision,meta=provider.complete(body,key)
        validate(decision,PAYLOAD)
        usage={k:meta[k] for k in ("input_tokens","output_tokens","total_tokens","elapsed_ms")}
        if (any(type(v) is not int or v<0 for v in usage.values()) or
                usage["input_tokens"]+usage["output_tokens"]!=usage["total_tokens"]):
            raise ValueError("invalid_usage")
        state="provisional"
        result={"decision":decision,"usage":usage,
                "expected_relation_match":decision["relation"]==EXPECTED}
        error=None
    except Exception as exc:
        # Do not store arbitrary exception text, request body or model output.
        result=None
        usage=None
        if isinstance(exc,ProviderError) and str(exc)=="quota_pause_429":
            state,error="quota_pause","quota_pause_429"
        else:
            state,error="unknown_outcome","provider_or_validation_failed"
    # A fresh fetch is mandatory; an interrupted final commit leaves the
    # pre-call lease in the remote journal and no subsequent call is allowed.
    cp=WorkerCheckpoint(root/"after",remote,provider)
    try:
        records=cp.journal.snapshot()["attempts"]
        if len(records)!=1 or records[0]["attempt_id"]!=attempt or records[0]["state"]!="leased":
            raise CheckpointError("remote_lease_changed")
        cp.journal.finish(attempt,state=state,now=now(),result=result,
                          actual_tokens=usage["total_tokens"] if usage else None,error_code=error)
        record=cp.journal.snapshot()["attempts"][0]
        cp.publish("Record synthetic worker outcome")
        return report(record,1)
    finally:
        cp.close()

class MockProvider(GroqProvider):
    name="mock"
    def complete(self,body,key):
        return {"relation":EXPECTED,"grade_comparison":"same_or_overlapping",
            "rationale":"The first task includes an extra calculation.",
            "wa_components":["area","perimeter"],"va_components":["area"],
            "evidence_ids":[TASK+":a",TASK+":b"]}, {
            "input_tokens":500,"output_tokens":200,"total_tokens":700,"elapsed_ms":1}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--remote",required=True)
    p.add_argument("--live",action="store_true")
    p.add_argument("--initialize",action="store_true")
    p.add_argument("--verify-only",action="store_true")
    a=p.parse_args()
    provider=GroqProvider() if a.live else MockProvider()
    key=os.environ.pop("GROQ_API_KEY","") if a.live else "mock"
    try:
        value=execute(a.root,a.remote,provider,key,initialize=a.initialize,verify_only=a.verify_only)
    except (CheckpointError,QueueError,ValueError):
        print("Worker stopped: state or configuration failure; no automatic retry")
        raise SystemExit(1) from None
    print(json.dumps(value,sort_keys=True))
    if value["state"]!="provisional" or (a.verify_only and value["provider_calls"]!=0):
        raise SystemExit(1)

if __name__=="__main__":
    main()
