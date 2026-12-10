"""Immutable normalized result validation, separate from reservation metadata.

The public validate_bundle entry point is synthetic-only; academic offline
and live wrappers bind their own exact scope, schema and provenance. No raw
request/response, credentials or execution authority. A hash proves integrity,
not provider authenticity or scientific correctness.
"""
from datetime import datetime, timezone
import json

from auditor.adapters import (FAILURES, digest, encode, prepare_synthetic,
                             validate_decision)
from auditor.ledger import HEX, require, utc

SCHEMA = "yggdrasil-mock-results-v1"
MAX_RESULT_BYTES = 100_000
BINDING = {"run_id","activation_sha","reservation_commit","plan_sha256","claim_commit"}
LEDGER_FIELDS = {"request_sha256","provider","reserved_tokens","status",
                 "reserved_at","finished_at","receipt"}
COUNTS = {"prompt_tokens","completion_tokens","total_tokens"}

def validate_bundle(bundle, batch, claim_commit):
    return _validate_bundle(bundle,batch,claim_commit,academic_prepared=None)

def _validate_bundle(bundle,batch,claim_commit,*,academic_prepared,academic_live=False):
    require(not academic_live or academic_prepared is not None,"result_live_scope")
    require(isinstance(bundle,dict) and set(bundle)=={"schema","mode","binding",
        "records","ledger","canonical_changes"}, "result_schema")
    require(bundle["schema"]==(SCHEMA if academic_prepared is None else
            "yggdrasil-academic-live-results-v1" if academic_live else "yggdrasil-academic-offline-results-v1")
            and bundle["mode"]==("offline_mock" if academic_prepared is None else
            "academic_live" if academic_live else "academic_offline_rehearsal")
            and type(bundle["canonical_changes"]) is int and bundle["canonical_changes"]==0,
            "result_mock_only")
    require("claim" in batch and isinstance(claim_commit,str)
            and HEX.fullmatch(claim_commit), "result_claim")
    claim=batch["claim"]
    expected={"run_id":claim["run_id"],"activation_sha":claim["activation_sha"],
        "reservation_commit":claim["reservation_commit"],"plan_sha256":batch["plan_hash"],
        "claim_commit":claim_commit}
    require(bundle["binding"]==expected,"result_binding")
    attempts={a["identity"]["request_sha256"]:a for a in batch["attempts"]}
    require(all(a["identity"]["scope"]==("synthetic" if academic_prepared is None else "frozen_wa_va") for a in attempts.values()),
            "result_mock_only")
    if academic_prepared is not None:
        require(set(academic_prepared)==set(attempts) and len(attempts)==8,"result_coverage")
    require(isinstance(bundle["records"],list) and isinstance(bundle["ledger"],list)
            and len(bundle["records"])==len(bundle["ledger"])==len(attempts),
            "result_coverage")
    if academic_prepared is not None:
        require(all(isinstance(r,dict) and isinstance(r.get("identity"),dict) for r in bundle["records"])
                and [r["identity"].get("request_sha256") for r in bundle["records"]]==
                [a["identity"]["request_sha256"] for a in batch["attempts"]],"result_order")
    rows={}
    for row in bundle["ledger"]:
        require(isinstance(row,dict) and set(row)==LEDGER_FIELDS,"result_ledger")
        key=row["request_sha256"]
        require(key in attempts and key not in rows,"result_coverage")
        a=attempts[key]
        require(row["provider"]==a["identity"]["provider"]
                and row["reserved_tokens"]==a["reserved_tokens"]
                and type(row["reserved_tokens"]) is int,"result_ledger")
        rows[key]=row
    seen=set()
    reported=0
    attempted=0
    complete=0
    unknown=0
    overruns=0
    stopped=False
    last_finished=None
    for record in bundle["records"]:
        require(isinstance(record,dict) and isinstance(record.get("identity"),dict),
                "result_record")
        key=record["identity"].get("request_sha256")
        require(key in attempts and key not in seen,"result_coverage")
        seen.add(key)
        identity=attempts[key]["identity"]
        p=(prepare_synthetic(identity["validator_id"]) if academic_prepared is None else academic_prepared[key])
        require(identity==record["identity"]==p.identity,"result_identity")
        row=rows[key]
        status=record.get("status")
        receipt=row["receipt"]
        if status=="not_run":
            require(set(record)=={"identity","status"} and receipt is None
                and row["status"] in ("pending","unknown")
                and row["reserved_at"] is None and row["finished_at"] is None
                and (stopped or academic_prepared is not None),"result_not_run")
            stopped=True
            continue
        require(not stopped and status in FAILURES|{"provisional"},"result_sequence")
        require(row["status"]==("unknown" if status=="transport_unknown_outcome" else "finished")
            and isinstance(receipt,dict) and set(receipt)=={"status","usage",
                "response_sha256","reservation_exceeded"} and receipt["status"]==status,
                "result_receipt")
        require(utc(claim["claimed_at"])<=utc(row["reserved_at"])<utc(batch["expires_at"])
            and utc(row["reserved_at"])<=utc(row["finished_at"]),"result_time")
        if academic_live:
            require(utc(row["finished_at"])<utc(batch["expires_at"]),"result_live_expiry")
        if academic_live and last_finished is not None:
            require((utc(row["reserved_at"])-last_finished).total_seconds()>=61,"result_live_spacing")
        last_finished=utc(row["finished_at"])
        attempted+=1
        if status=="provisional":
            require(set(record)=={"identity","status","decision","usage","response_sha256"},
                    "result_record")
            validate_decision(p,record["decision"])
            if academic_live:
                require("OFFLINE FIXTURE ONLY" not in record["decision"]["rationale"],"result_fixture_marker")
            require(isinstance(record["response_sha256"],str)
                and HEX.fullmatch(record["response_sha256"])
                and record["response_sha256"]==receipt["response_sha256"],"result_digest")
            usage=record["usage"]
            require(isinstance(usage,dict)
                and set(usage)==(COUNTS|({"reported_zero_cost"} if p.provider.name=="openrouter" else set())),
                "result_usage")
            if p.provider.name=="openrouter":
                require(usage["reported_zero_cost"] is True,"result_cost")
            counts={k:usage[k] for k in COUNTS}
            require(all(type(n) is int and n>=0 for n in counts.values())
                and counts["total_tokens"]==counts["prompt_tokens"]+counts["completion_tokens"]
                and counts==receipt["usage"],"result_usage")
            over=counts["total_tokens"]>row["reserved_tokens"]
            reported+=counts["total_tokens"]
            complete+=1
        else:
            require(set(record)=={"identity","status"}
                and receipt["usage"] is None and receipt["response_sha256"] is None,
                "result_failure")
            unknown+=1
            over=False
        require(receipt["reservation_exceeded"] is over,"result_overrun")
        overruns+=int(over)
        stopped=status!="provisional" or over
    require(seen==set(attempts),"result_coverage")
    require(len(encode(bundle))<=MAX_RESULT_BYTES,"result_size")
    return {"attempts":len(attempts),"attempted":attempted,"provisional":complete,
            "not_run":len(attempts)-attempted,"usage_unknown":unknown,
            "reported_tokens":reported,"reserved_tokens":sum(a["reserved_tokens"] for a in attempts.values()),
            "overruns":overruns}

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
