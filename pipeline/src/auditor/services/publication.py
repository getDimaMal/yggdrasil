"""Execution result validation and publication."""
import json
from datetime import datetime, timezone
from auditor.models.integrity import digest, encode, HEX, require, utc
from auditor.models.wire import receipt_usage_counts
from auditor.models.receipts import (validate_receipt, validate_result_schema,
    result_envelope, MAX_RESULT_BYTES, BINDING)
from auditor.services.planning import verify_transition
from auditor.adapters.github import (verify_observation_continuity,
    encode_receipt_lines, decode_receipt_lines)

def validate_mock_bundle(bundle, batch, claim_commit,*,experiment):
    return _validate_bundle(bundle,batch,claim_commit,academic_prepared=None,experiment=experiment)

def _validate_bundle(bundle,batch,claim_commit,*,experiment,academic_prepared,academic_live=False):
    policy=experiment.profile.policy
    validate_result_schema(bundle)
    require(len(encode(bundle)) <= policy.max_result_bytes, "result_size")
    require(not academic_live or academic_prepared is not None,"result_live_scope")
    academic = academic_prepared is not None
    if academic:
        require(set(academic_prepared)=={a["identity"]["request_sha256"] for a in batch["attempts"]},
                "result_coverage")
    return validate_receipt(bundle,batch,claim_commit,
        mode="offline_mock" if not academic else "academic_live" if academic_live else "academic_offline_rehearsal",
        scope=experiment.profile.scope if academic else "synthetic",
        prepared_for=(lambda identity: academic_prepared[identity["request_sha256"]]) if academic
            else (lambda identity: experiment.prepare_synthetic(identity["validator_id"])),
        validate_decision=experiment.validate_live_decision if academic_live else experiment.validate_decision,
        usage_counts=receipt_usage_counts, expected_count=policy.max_requests if academic else None,
        ordered=academic, allow_initial_not_run=academic, strict_expiry=academic_live,
        min_spacing=policy.spacing_seconds if academic_live else 0)


def build_bundle(result,batch,claim_commit,*,experiment):
    bundle=json.loads(encode(result_envelope(result)))
    validate_mock_bundle(bundle,batch,claim_commit,experiment=experiment)
    return bundle

def result_pointer(bundle,batch,claim_commit,*,experiment,now=None):
    totals=validate_mock_bundle(bundle,batch,claim_commit,experiment=experiment)
    now=datetime.now(timezone.utc) if now is None else utc(now)
    require(now>=utc(batch["claim"]["claimed_at"])
        and all(row["finished_at"] is None or utc(row["finished_at"])<=now
                for row in bundle["ledger"]),"result_time")
    return {"claim_commit":claim_commit,"bundle_sha256":digest(encode(bundle)),
            "recorded_at":now.isoformat(),"totals":totals}

def validate_rehearsal_bundle(bundle,batch,claim_commit,*,experiment):
    views,expected=experiment.receipt_contexts()
    require(batch["attempts"]==expected,"academic_result_frozen_set")
    return _validate_bundle(bundle,batch,claim_commit,academic_prepared=views,experiment=experiment)

def validate_runner_bundle(bundle,batch,claim_commit,*,experiment):
    views,expected=experiment.receipt_contexts()
    require(batch["attempts"]==expected,"academic_result_frozen_set")
    return _validate_bundle(bundle,batch,claim_commit,academic_prepared=views,academic_live=True,experiment=experiment)

def receipt_lines(bundle,batch,claim_commit,*,experiment):
    validate_runner_bundle(bundle,batch,claim_commit,experiment=experiment)
    return encode_receipt_lines(bundle)

def attach_observed_receipt(logs,*,batch,claim_commit,observation,identity,experiment):
    """Attach the verified job metadata to logs fetched by the trusted controller."""
    verify_observation_continuity(batch["claim"],observation,identity=identity)
    runner,sha=decode_receipt_lines(logs)
    validate_runner_bundle(runner,batch,claim_commit,experiment=experiment)
    bundle = {**runner,"origin":{**observation,"receipt_sha256":sha}}
    require(len(encode(bundle)) <= experiment.profile.policy.max_result_bytes, "result_size")
    return bundle

def validate_live_bundle(bundle,batch,claim_commit,*,experiment,identity):
    require(isinstance(bundle,dict) and "origin" in bundle,"live_result_origin")
    o=bundle["origin"]
    runner={k:v for k,v in bundle.items() if k!="origin"}
    require(isinstance(o,dict) and o.get("receipt_sha256")==digest(encode(runner)),
            "live_result_origin")
    require("observation" in batch["claim"], "controller_observation")
    verify_observation_continuity(batch["claim"],
        {k:v for k,v in o.items() if k!="receipt_sha256"}, identity=identity)
    require(len(encode(bundle))<=min(MAX_RESULT_BYTES, experiment.profile.policy.max_result_bytes),"result_size")
    return validate_runner_bundle(runner,batch,claim_commit,experiment=experiment)


def build_publication(previous,head,bundle,*,identity,experiment,now=None):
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
    verify_transition(previous,candidate,previous_commit=head,experiment=experiment)
    return candidate,pointer
