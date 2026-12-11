"""Versioned v1 receipt policy and publication metadata; not an execution grant."""
import base64
import json
import re
from datetime import datetime, timezone
from auditor.models.integrity import digest, encode, HEX, require, utc
from auditor.models.wire import receipt_usage_counts
from auditor.models.receipts import validate_receipt, MAX_RESULT_BYTES, BINDING
from auditor.services.planning import verify_extension
from auditor.adapters.github import verify_observation_continuity

SCHEMA = "yggdrasil-mock-results-v1"

def validate_bundle(bundle, batch, claim_commit,*,experiment):
    return _validate_bundle(bundle,batch,claim_commit,academic_prepared=None,experiment=experiment)

def _validate_bundle(bundle,batch,claim_commit,*,experiment,academic_prepared,academic_live=False):
    policy=experiment.profile.policy
    require(not academic_live or academic_prepared is not None,"result_live_scope")
    academic = academic_prepared is not None
    if academic:
        require(set(academic_prepared)=={a["identity"]["request_sha256"] for a in batch["attempts"]},
                "result_coverage")
    return validate_receipt(bundle,batch,claim_commit,
        schema=SCHEMA if not academic else LIVE_SCHEMA if academic_live else "yggdrasil-academic-offline-results-v1",
        mode="offline_mock" if not academic else "academic_live" if academic_live else "academic_offline_rehearsal",
        scope=experiment.profile.scope if academic else "synthetic",
        prepared_for=(lambda identity: academic_prepared[identity["request_sha256"]]) if academic
            else (lambda identity: experiment.prepare_synthetic(identity["validator_id"])),
        validate_decision=experiment.validate_live_decision if academic_live else experiment.validate_decision,
        usage_counts=receipt_usage_counts, expected_count=policy.max_requests if academic else None,
        ordered=academic, allow_initial_not_run=academic, strict_expiry=academic_live,
        min_spacing=policy.spacing_seconds if academic_live else 0)


def build_bundle(result,batch,claim_commit,*,experiment):
    require(isinstance(result,dict) and set(result)=={"mode","binding","records",
        "ledger","canonical_changes"},"result_schema")
    bundle=json.loads(encode({"schema":SCHEMA,**result}))
    validate_bundle(bundle,batch,claim_commit,experiment=experiment)
    return bundle

def result_pointer(bundle,batch,claim_commit,*,experiment,now=None):
    totals=validate_bundle(bundle,batch,claim_commit,experiment=experiment)
    now=datetime.now(timezone.utc) if now is None else utc(now)
    require(now>=utc(batch["claim"]["claimed_at"])
        and all(row["finished_at"] is None or utc(row["finished_at"])<=now
                for row in bundle["ledger"]),"result_time")
    return {"claim_commit":claim_commit,"bundle_sha256":digest(encode(bundle)),
            "recorded_at":now.isoformat(),"totals":totals}

def validate_frozen_offline_bundle(bundle,batch,claim_commit,*,experiment):
    views,expected=experiment.frozen_receipt_views()
    require(batch["attempts"]==expected,"academic_result_frozen_set")
    return _validate_bundle(bundle,batch,claim_commit,academic_prepared=views,experiment=experiment)

LIVE_SCHEMA="yggdrasil-academic-live-results-v1"
MARKER="YGG046-LIVE-RECEIPT"
CHUNK=1800

def validate_runner_bundle(bundle,batch,claim_commit,*,experiment):
    views,expected=experiment.frozen_receipt_views()
    require(batch["attempts"]==expected,"academic_result_frozen_set")
    return _validate_bundle(bundle,batch,claim_commit,academic_prepared=views,academic_live=True,experiment=experiment)

def receipt_lines(bundle,batch,claim_commit,*,experiment):
    validate_runner_bundle(bundle,batch,claim_commit,experiment=experiment)
    raw=encode(bundle)
    require(len(raw)<=MAX_RESULT_BYTES,"result_size")
    b64=base64.b64encode(raw).decode("ascii")
    parts=[b64[i:i+CHUNK] for i in range(0,len(b64),CHUNK)]
    return [f"{MARKER} {i+1}/{len(parts)} {digest(raw)} {p}" for i,p in enumerate(parts)]

def attach_observed_receipt(logs,*,batch,claim_commit,observation,identity,experiment):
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
    validate_runner_bundle(runner,batch,claim_commit,experiment=experiment)
    return {**runner,"origin":{**observation,"receipt_sha256":sha}}

def validate_live_bundle(bundle,batch,claim_commit,*,experiment,identity=None):
    require(isinstance(bundle,dict) and "origin" in bundle,"live_result_origin")
    o=bundle["origin"]
    runner={k:v for k,v in bundle.items() if k!="origin"}
    require(isinstance(o,dict) and o.get("receipt_sha256")==digest(encode(runner)),
            "live_result_origin")
    if "observation" in batch["claim"]:
        verify_observation_continuity(batch["claim"],
            {k:v for k,v in o.items() if k!="receipt_sha256"},
            identity=experiment.profile.historical_identity if identity is None else identity)
    else:
        # Legacy receipts retain their exact shape and historical values.
        # This is a read/verification contract, not permission to publish.
        historical = experiment.profile.historical_identity
        require(set(o)=={"run_id","job_id","workflow","job","run_attempt","receipt_sha256"}
            and o["run_id"]==batch["claim"]["run_id"]
            and o["workflow"]==historical.workflow and o["job"]==historical.job_key
            and type(o["run_attempt"]) is int and o["run_attempt"]==1
            and isinstance(o["job_id"],str) and o["job_id"].isascii() and o["job_id"].isdigit()
            and 0<len(o["job_id"])<=24 and o["job_id"][0]!="0","live_result_origin")
    require(len(encode(bundle))<=MAX_RESULT_BYTES,"result_size")
    return validate_runner_bundle(runner,batch,claim_commit,experiment=experiment)

def candidate_publication(previous,head,bundle,*,identity,experiment,now=None):
    require(bool(previous["batches"]) and isinstance(head,str) and HEX.fullmatch(head),"result_claim")
    batch=previous["batches"][-1]
    require("claim" in batch and "result" not in batch and "closure" not in batch,
            "result_already_finalized")
    require("observation" in batch["claim"],"controller_observation")
    totals=validate_live_bundle(bundle,batch,head,identity=identity,experiment=experiment)
    current=datetime.now(timezone.utc) if now is None else utc(now)
    require(current>=utc(batch["claim"]["claimed_at"]) and
        all(row["finished_at"] is None or utc(row["finished_at"])<=current
            for row in bundle["ledger"]),"result_time")
    pointer={"claim_commit":head,"bundle_sha256":digest(encode(bundle)),
        "recorded_at":current.isoformat(),"totals":totals}
    candidate=json.loads(encode(previous))
    candidate["batches"][-1]["result"]=pointer
    verify_extension(previous,candidate,previous_commit=head,experiment=experiment)
    return candidate,pointer
