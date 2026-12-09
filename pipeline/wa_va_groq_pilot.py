"""Explicitly authorized, frozen four-pair WA/VA pilot.

Only CC BY 4.0 descriptors verified against the pinned source enter the
provider. Never export input text or raw response. Persist attributed
provisional decisions and usage in a dedicated Git journal. No retries.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time

from ai_analytical_auditor import task_payload, encode, validate
from attempt_journal import QueueError, digest
from git_checkpoint import GitCheckpoint, CheckpointError
from llm_providers import GroqProvider, ProviderError, GROQ_MODEL, GROQ_MAX_OUTPUT
from learning_commons_frameworks import stream, URL, NODES_SHA
from wa_reconcile import read_verified, CASE_EXPORT_SHA
from wa_va_groq_preflight import (LIMIT, RIGHTS_FILE, TASKS_SHA, descriptors,
    enrich, verify_descriptor, plan, check_rights, sha)

PROTOCOL="wa-va-groq-pilot-v1"
STATE_REF="refs/heads/state/auditor-wa-va-groq-v1"
LIMITS={"max_daily_calls":4,"max_daily_tokens":30000,
        "max_minute_calls":1,"max_minute_tokens":7500}
QUOTA=("x-ratelimit-remaining-requests","x-ratelimit-remaining-tokens")
USAGE=("input_tokens","output_tokens","total_tokens","elapsed_ms")
NOTICE="AI-generated provisional comparison/adaptation; not an official standard or endorsed equivalence."

def now():
    return datetime.now(timezone.utc)

def authorize(review):
    check_rights(review)
    if (review["decision"]!="approved_bounded_four_pair_pilot"
            or review["dataset_catalog"]["status"]!="math_open_confirmed_owner_screenshots"
            or review["groq"]["account_zdr"]!="inference_apis_enabled_owner_screenshot_2026-12-09"
            or review["groq"]["tier"]!="owner_confirmed_free"
            or review["activation"]["max_attempts"]!=LIMIT
            or review["activation"]["source_text_publication"] is not False
            or review["activation"]["provisional_outputs_only"] is not True):
        raise ValueError("bounded_rights_gate_closed")

def prepare(tasks,verified,review,prior,provider):
    authorize(review)
    if provider.name!="groq" or provider.model!=GROQ_MODEL:
        raise ValueError("provider_gate_closed")
    preflight=plan(tasks,verified,review,prior)
    if preflight["prepared_requests"]!=LIMIT or preflight["oversize_held"]:
        raise ValueError("preflight_not_ready")
    credits={n["id"]:n for n in preflight["evidence"]}
    manifest_sha=digest({"source":NODES_SHA,"tasks":TASKS_SHA,"rights":digest(review),
                         "requests":preflight["tasks"]})
    result={}
    for t,row in zip(tasks,preflight["tasks"]):
        payload=task_payload(t,verified)
        body=provider.prepare(payload)
        request_sha=sha(encode(body))
        if request_sha!=row["request_sha256"]:
            raise ValueError("request_digest_changed")
        tid=t["task_id"]
        result[tid]={"payload":payload,"body":body,
            "reservation":row["token_reservation_heuristic"],
            "credits":[credits[i] for i in row["evidence_ids"]],
            "identity":{"task_id":tid,"source_sha256":manifest_sha,
                        "protocol":PROTOCOL,"provider":"groq","model":GROQ_MODEL,
                        "request_sha256":request_sha}}
    return result

def normalize(decision,meta,t):
    validate(decision,t["payload"])
    usage={k:meta[k] for k in USAGE}
    if any(type(v) is not int or v<0 for v in usage.values()) or (
            usage["input_tokens"]+usage["output_tokens"]!=usage["total_tokens"]):
        raise ValueError("invalid_usage")
    quota={k:meta.get("quota_headers",{}).get(k) for k in QUOTA}
    if any(v is not None and (type(v) is not int or v<0) for v in quota.values()):
        raise ValueError("invalid_quota")
    return {"decision":decision,"usage":usage,"quota":quota,
            "attribution":t["credits"],"source_url":URL,"source_sha256":NODES_SHA,
            "primary_tasks_sha256":TASKS_SHA,"change_notice":NOTICE,
            "review_status":"ai_provisional_api"}

class PilotCheckpoint(GitCheckpoint):
    state_ref=STATE_REF
    def __init__(self,root,remote,tasks,*,allow_initialize=False):
        self.tasks=tasks
        super().__init__(root,remote,allow_initialize=allow_initialize)
    def validate_snapshot(self,snapshot):
        seen=set()
        for r in snapshot["attempts"]:
            tid=r["task_id"]
            t=self.tasks.get(tid)
            if (not t or tid in seen or r["identity"]!=t["identity"]
                or r["attempt_id"]!=digest(t["identity"]) or r["provider"]!="groq"
                or r["request_sha256"]!=t["identity"]["request_sha256"]
                or r["token_reservation"]!=t["reservation"]):
                raise CheckpointError("invalid_pilot_identity")
            seen.add(tid)
            if r["state"]=="provisional":
                v=r["result"]
                expected=normalize(v["decision"],{**v["usage"],"quota_headers":v["quota"]},t)
                if v!=expected or r["actual_tokens"]!=v["usage"]["total_tokens"]:
                    raise CheckpointError("invalid_saved_result")
            elif r["state"] not in ("leased","unknown_outcome","quota_pause","failed_terminal") or r["result"] is not None:
                raise CheckpointError("invalid_saved_state")

def select(records,tasks):
    if any(r["state"]!="provisional" for r in records):
        return None,"paused_unresolved"
    pending=[t for i,t in tasks.items() if i not in {r["task_id"] for r in records}]
    if not pending:
        return None,"completed"
    if records:
        q=max(records,key=lambda r:r["finished_at"])["result"]["quota"]
        if any(q[k] is None for k in QUOTA):
            return None,"paused_missing_quota"
        if q[QUOTA[0]]<1 or q[QUOTA[1]]<pending[0]["reservation"]:
            return None,"paused_provider_quota"
    return pending[0],"pending"

def summary(records,prior,calls,status):
    refs={r["task_id"]:r for r in prior["decisions"]}
    completed=[r for r in records if r["state"]=="provisional"]
    pairs=[]
    for r in completed:
        d=r["result"]["decision"]
        ref=refs[r["task_id"]]
        pairs.append({"task_id":r["task_id"],"groq_relation":d["relation"],
            "prior_relation":ref["proposed_relation"],
            "relation_agreement":d["relation"]==ref["proposed_relation"],
            "grade_agreement":d["grade_comparison"]==ref["grade_comparison"],
            "tokens":r["actual_tokens"]})
    return {"protocol":PROTOCOL,"status":status,"planned":LIMIT,"completed":len(completed),
        "held":len(records)-len(completed),"pending":LIMIT-len(records),
        "provider_calls_this_run":calls,"total_tokens":sum(r["actual_tokens"] for r in completed),
        "relation_agreements":sum(p["relation_agreement"] for p in pairs),
        "comparisons":pairs,"reference_status":"prior_AI_judgments_not_ground_truth",
        "accepted_labels":0,"main_graph_modified":False,"source_text_publication":False}

def execute(root,remote,tasks,prior,provider,*,key="",initialize=False,verify_only=False,
            sleep=time.sleep):
    if initialize and verify_only:
        raise ValueError("invalid_init")
    if not verify_only and not key:
        raise ValueError("missing_key")
    calls=0
    for i in range(LIMIT+1):
        cp=PilotCheckpoint(root/("before-"+str(i)),remote,tasks,
                           allow_initialize=initialize and i==0)
        try:
            records=cp.journal.snapshot()["attempts"]
            task,status=select(records,tasks)
            if verify_only or task is None or i==LIMIT:
                return summary(records,prior,calls,status)
            # No calls from read-only restore. At most one call per rolling minute.
            if records:
                elapsed=(now()-datetime.fromisoformat(max(r["reserved_at"] for r in records))).total_seconds()
                if elapsed<65:
                    sleep(65-max(0,elapsed))
                    # Refresh remote state before reserving after cooldown.
                    cp.close()
                    cp=PilotCheckpoint(root/("refresh-"+str(i)),remote,tasks)
                    records=cp.journal.snapshot()["attempts"]
                    task,status=select(records,tasks)
                    if task is None:
                        return summary(records,prior,calls,status)
            try:
                attempt=cp.journal.reserve(**task["identity"],now=now(),
                    token_reservation=task["reservation"],**LIMITS)
            except QueueError as exc:
                if str(exc)=="quota_pause":
                    return summary(records,prior,calls,"paused_local_quota")
                raise
            cp.publish("Reserve WA VA pilot attempt")
        finally:
            cp.close()
        calls+=1
        try:
            decision,meta=provider.complete(task["body"],key)
            result=normalize(decision,meta,task)
            state,error="provisional",None
        except Exception as exc:
            result=None
            if isinstance(exc,ProviderError) and str(exc)=="quota_pause_429":
                state,error="quota_pause","quota_pause_429"
            else:
                state,error="unknown_outcome","provider_or_validation_failed"
        cp=PilotCheckpoint(root/("after-"+str(i)),remote,tasks)
        try:
            cp.journal.finish(attempt,state=state,now=now(),result=result,
                actual_tokens=result["usage"]["total_tokens"] if result else None,error_code=error)
            cp.publish("Record attributed WA VA provisional outcome")
        finally:
            cp.close()
    raise AssertionError("unreachable")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("tasks","case","root"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--remote",required=True)
    p.add_argument("--initialize",action="store_true")
    p.add_argument("--verify-only",action="store_true")
    a=p.parse_args()
    key=os.environ.pop("GROQ_API_KEY","")
    try:
        review=json.loads(RIGHTS_FILE.read_text())
        authorize(review)
        tasks=enrich(read_verified(a.tasks,TASKS_SHA)[:LIMIT],read_verified(a.case,CASE_EXPORT_SHA))
        wanted=descriptors(tasks)
        verified={}
        def consume(n):
            i=n["identifier"]
            if i in wanted:
                if i in verified:
                    raise ValueError("duplicate_evidence")
                verified[i]=verify_descriptor(n,wanted[i])
        stream(URL,consume,512*1024*1024,NODES_SHA)
        prior=json.loads((Path(__file__).parent/"audits"/"wa_va_verified_review_batch_01.json").read_text())
        provider=GroqProvider()
        prepared=prepare(tasks,verified,review,prior,provider)
        result=execute(a.root,a.remote,prepared,prior,provider,key=key,
                       initialize=a.initialize,verify_only=a.verify_only)
        print(json.dumps(result,sort_keys=True))
    except Exception:
        print("WA VA pilot stopped: configuration, source or checkpoint validation failed. No automatic retry.")
        raise SystemExit(1) from None

if __name__=="__main__":
    main()
