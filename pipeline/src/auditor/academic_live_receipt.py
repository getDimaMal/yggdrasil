"""Live receipt delivery format; no raw prompts/responses or credentials.

Controller must independently fetch logs for the exact successful run/job
from GitHub. Digests prove consistency, not provider origin. The protected
owner publication is the trust boundary; never accept user-supplied logs
as authenticated run metadata.
"""
import base64
import json
import re
from datetime import datetime,timezone

from auditor.academic_receipts import frozen_receipt_views
from auditor.academic_gate import WORKFLOW, JOB
from auditor.adapters import digest,encode
from auditor.ledger import require,utc,HEX
from auditor.journal import verify_extension
from auditor.results import _validate_bundle, MAX_RESULT_BYTES

SCHEMA="yggdrasil-academic-live-results-v1"
MARKER="YGG046-LIVE-RECEIPT"
CHUNK=1800
JOB_NAME="YGG-046 authorized academic pilot"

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

def attach_observed_receipt(logs,*,batch,claim_commit,run_id,job_id):
    """Input must be the independently fetched successful job logs."""
    require(isinstance(logs,str) and len(logs)<=4_000_000,"live_log_size")
    require(run_id==batch["claim"]["run_id"] and isinstance(job_id,str)
        and job_id.isascii() and job_id.isdigit() and 0<len(job_id)<=24 and job_id[0]!="0",
        "live_log_binding")
    rows=[line[line.index(MARKER):] for line in logs.splitlines() if MARKER in line]
    require(0<len(rows)<=80,"live_log_chunks")
    parts=[]
    sha=None
    for i,row in enumerate(rows,1):
        m=re.fullmatch(r"YGG046-LIVE-RECEIPT (\d+)/(\d+) ([0-9a-f]{64}) ([A-Za-z0-9+/=]{1,1800})",row)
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
    return {**runner,"origin":{"run_id":run_id,"job_id":job_id,"workflow":WORKFLOW,
        "job":JOB,"run_attempt":1,"receipt_sha256":sha}}

def validate_live_bundle(bundle,batch,claim_commit):
    require(isinstance(bundle,dict) and "origin" in bundle,"live_result_origin")
    o=bundle["origin"]
    runner={k:v for k,v in bundle.items() if k!="origin"}
    require(isinstance(o,dict) and set(o)=={"run_id","job_id","workflow","job",
        "run_attempt","receipt_sha256"} and o["run_id"]==batch["claim"]["run_id"]
        and o["workflow"]==WORKFLOW and o["job"]==JOB
        and type(o["run_attempt"]) is int and o["run_attempt"]==1
        and isinstance(o["job_id"],str) and o["job_id"].isascii() and o["job_id"].isdigit()
        and 0<len(o["job_id"])<=24 and o["job_id"][0]!="0"
        and o["receipt_sha256"]==digest(encode(runner)),"live_result_origin")
    require(len(encode(bundle))<=MAX_RESULT_BYTES,"result_size")
    return validate_runner_bundle(runner,batch,claim_commit)

def candidate_publication(previous,head,bundle,*,now=None):
    require(bool(previous["batches"]) and isinstance(head,str) and HEX.fullmatch(head),"result_claim")
    batch=previous["batches"][-1]
    require("claim" in batch and "result" not in batch,"result_already_finalized")
    totals=validate_live_bundle(bundle,batch,head)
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
