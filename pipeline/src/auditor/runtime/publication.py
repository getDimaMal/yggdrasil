"""Versioned v1 receipt policy and publication metadata; not an execution grant."""
import base64
import json
import re
from datetime import datetime, timezone
from auditor.integrity import digest, encode, HEX, require, utc
from auditor.protocols.wa_va_multi_agent_v1 import (prepare_synthetic, validate_decision,
    validate_live_decision, frozen_receipt_views, MAX_REQUESTS, SPACING_SECONDS)
from auditor.providers.adapters import receipt_usage_counts
from auditor.storage.receipts import validate_receipt, MAX_RESULT_BYTES, BINDING
from auditor.runtime.planning import verify_extension
from auditor.runtime.authorization import verify_observation_continuity
from auditor.runtime.context import load_historical_identity

SCHEMA = "yggdrasil-mock-results-v1"

def validate_bundle(bundle, batch, claim_commit):
    return _validate_bundle(bundle,batch,claim_commit,academic_prepared=None)

def _validate_bundle(bundle,batch,claim_commit,*,academic_prepared,academic_live=False):
    require(not academic_live or academic_prepared is not None,"result_live_scope")
    academic = academic_prepared is not None
    if academic:
        require(set(academic_prepared)=={a["identity"]["request_sha256"] for a in batch["attempts"]},
                "result_coverage")
    return validate_receipt(bundle,batch,claim_commit,
        schema=SCHEMA if not academic else LIVE_SCHEMA if academic_live else "yggdrasil-academic-offline-results-v1",
        mode="offline_mock" if not academic else "academic_live" if academic_live else "academic_offline_rehearsal",
        scope="frozen_wa_va" if academic else "synthetic",
        prepared_for=(lambda identity: academic_prepared[identity["request_sha256"]]) if academic
            else (lambda identity: prepare_synthetic(identity["validator_id"])),
        validate_decision=validate_live_decision if academic_live else validate_decision,
        usage_counts=receipt_usage_counts, expected_count=MAX_REQUESTS if academic else None,
        ordered=academic, allow_initial_not_run=academic, strict_expiry=academic_live,
        min_spacing=SPACING_SECONDS if academic_live else 0)


def build_bundle(result,batch,claim_commit):
    require(isinstance(result,dict) and set(result)=={"mode","binding","records",
        "ledger","canonical_changes"},"result_schema")
    bundle=json.loads(encode({"schema":SCHEMA,**result}))
    validate_bundle(bundle,batch,claim_commit)
    return bundle

def result_pointer(bundle,batch,claim_commit,*,now=None):
    totals=validate_bundle(bundle,batch,claim_commit)
    now=datetime.now(timezone.utc) if now is None else utc(now)
    require(now>=utc(batch["claim"]["claimed_at"])
        and all(row["finished_at"] is None or utc(row["finished_at"])<=now
                for row in bundle["ledger"]),"result_time")
    return {"claim_commit":claim_commit,"bundle_sha256":digest(encode(bundle)),
            "recorded_at":now.isoformat(),"totals":totals}

def validate_frozen_offline_bundle(bundle,batch,claim_commit):
    views,expected=frozen_receipt_views()
    require(batch["attempts"]==expected,"academic_result_frozen_set")
    return _validate_bundle(bundle,batch,claim_commit,academic_prepared=views)

LIVE_SCHEMA="yggdrasil-academic-live-results-v1"
MARKER="YGG046-LIVE-RECEIPT"
CHUNK=1800

def validate_runner_bundle(bundle,batch,claim_commit):
    views,expected=frozen_receipt_views()
    require(batch["attempts"]==expected,"academic_result_frozen_set")
    return _validate_bundle(bundle,batch,claim_commit,academic_prepared=views,academic_live=True)

def receipt_lines(bundle,batch,claim_commit):
    validate_runner_bundle(bundle,batch,claim_commit)
    raw=encode(bundle)
    require(len(raw)<=MAX_RESULT_BYTES,"result_size")
    b64=base64.b64encode(raw).decode("ascii")
    parts=[b64[i:i+CHUNK] for i in range(0,len(b64),CHUNK)]
    return [f"{MARKER} {i+1}/{len(parts)} {digest(raw)} {p}" for i,p in enumerate(parts)]

def attach_observed_receipt(logs,*,batch,claim_commit,observation,identity):
    """Attach the verified job metadata to logs fetched by the trusted controller."""
    verify_observation_continuity(batch["claim"],observation,identity=identity)
    require(isinstance(logs,str) and len(logs)<=4_000_000,"live_log_size")
    rows=[line[line.index(MARKER):] for line in logs.splitlines() if MARKER in line]
    require(0<len(rows)<=80,"live_log_chunks")
    parts=[]
    sha=None
    for i,row in enumerate(rows,1):
        m=re.fullmatch(re.escape(MARKER)+r" (\d+)/(\d+) ([0-9a-f]{64}) ([A-Za-z0-9+/=]{1,1800})",row)
        require(m is not None,"live_log_format")
        require(int(m[1])==i and int(m[2])==len(rows)
                and (sha is None or sha==m[3]),"live_log_order")
        sha=m[3]
        parts.append(m[4])
    raw=base64.b64decode("".join(parts),validate=True)
    require(len(raw)<=MAX_RESULT_BYTES and digest(raw)==sha,"live_log_digest")
    runner=json.loads(raw)
    require(raw==encode(runner),"live_log_encoding")
    validate_runner_bundle(runner,batch,claim_commit)
    return {**runner,"origin":{**observation,"receipt_sha256":sha}}

def validate_live_bundle(bundle,batch,claim_commit,*,identity=None):
    require(isinstance(bundle,dict) and "origin" in bundle,"live_result_origin")
    o=bundle["origin"]
    runner={k:v for k,v in bundle.items() if k!="origin"}
    require(isinstance(o,dict) and o.get("receipt_sha256")==digest(encode(runner)),
            "live_result_origin")
    if "observation" in batch["claim"]:
        verify_observation_continuity(batch["claim"],
            {k:v for k,v in o.items() if k!="receipt_sha256"},
            identity=load_historical_identity() if identity is None else identity)
    else:
        # Legacy receipts retain their exact shape and historical values.
        # This is a read/verification contract, not permission to publish.
        historical = load_historical_identity()
        require(set(o)=={"run_id","job_id","workflow","job","run_attempt","receipt_sha256"}
            and o["run_id"]==batch["claim"]["run_id"]
            and o["workflow"]==historical.workflow and o["job"]==historical.job_key
            and type(o["run_attempt"]) is int and o["run_attempt"]==1
            and isinstance(o["job_id"],str) and o["job_id"].isascii() and o["job_id"].isdigit()
            and 0<len(o["job_id"])<=24 and o["job_id"][0]!="0","live_result_origin")
    require(len(encode(bundle))<=MAX_RESULT_BYTES,"result_size")
    return validate_runner_bundle(runner,batch,claim_commit)

def candidate_publication(previous,head,bundle,*,identity,now=None):
    require(bool(previous["batches"]) and isinstance(head,str) and HEX.fullmatch(head),"result_claim")
    batch=previous["batches"][-1]
    require("claim" in batch and "result" not in batch and "closure" not in batch,
            "result_already_finalized")
    require("observation" in batch["claim"],"controller_observation")
    totals=validate_live_bundle(bundle,batch,head,identity=identity)
    current=datetime.now(timezone.utc) if now is None else utc(now)
    require(current>=utc(batch["claim"]["claimed_at"]) and
        all(row["finished_at"] is None or utc(row["finished_at"])<=current
            for row in bundle["ledger"]),"result_time")
    pointer={"claim_commit":head,"bundle_sha256":digest(encode(bundle)),
        "recorded_at":current.isoformat(),"totals":totals}
    candidate=json.loads(encode(previous))
    candidate["batches"][-1]["result"]=pointer
    verify_extension(previous,candidate,previous_commit=head)
    return candidate,pointer
