"""Offline academic receipt validation and content-addressed local readback.

Fixture records are explicitly marked and must never be accepted as real
scientific evidence. Production journal and result publication stay disabled.
"""
import json
import os
from pathlib import Path
from copy import deepcopy

from auditor.tests.support.experiment import exact_plan, SPACING_SECONDS
from auditor.tests.support.transport import rehearse_transport
from auditor.models.contracts import ValidationError
from auditor.models.integrity import digest, encode
from auditor.models.integrity import require
from auditor.tests.support.experiment import _validate_bundle
from auditor.models.receipts import BINDING

SCHEMA="yggdrasil-academic-offline-results-v1"

def validate_rehearsal(bundle,plan,prepared,batch,claim_commit):
    exact_plan(plan,prepared)
    require(batch["plan_hash"]==digest(encode(plan)) and batch["attempts"]==plan["attempts"],
            "academic_result_plan")
    return _validate_bundle(bundle,batch,claim_commit,
        academic_prepared={p.identity["request_sha256"]:p for p in prepared})

def save_rehearsal(result,plan,prepared,batch,claim_commit,root):
    bundle=json.loads(encode({"schema":SCHEMA,**result}))
    totals=validate_rehearsal(bundle,plan,prepared,batch,claim_commit)
    raw=encode(bundle)
    key=digest(raw)
    path=Path(root)/("offline-result-"+key+".json")
    # Exclusive fixture file, no overwrite, no publication to GitHub.
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,"wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    readback=path.read_bytes()
    require(digest(readback)==key and readback==raw
            and validate_rehearsal(json.loads(readback),plan,prepared,batch,claim_commit)==totals,
            "academic_result_readback")
    return bundle,totals

def verify_transport_rehearsal(plan,prepared,snapshot,claim,root):
    head,state=snapshot
    batch=state["batches"][-1]
    binding={k:claim[k] for k in BINDING}
    require(head==binding["claim_commit"] and claim["execution_authorized"] is False,
            "academic_fixture_claim")
    scenarios={}
    for fault in (None,"unavailable","unknown","invalid_response","overrun","short_wait"):
        name=fault or "success"
        result,stats=rehearse_transport(plan,prepared,binding,Path(root)/(name+".sqlite3"),fault=fault)
        bundle,totals=save_rehearsal(result,plan,prepared,batch,head,root)
        expected=8 if fault is None else 1
        require(stats["fixture_calls"]==expected and totals["attempted"]==expected
                and totals["not_run"]==8-expected,"academic_fixture_stop")
        require(stats["waits"]==([SPACING_SECONDS]*7 if fault is None else
                [SPACING_SECONDS] if fault=="short_wait" else []),"academic_fixture_pacing")
        require(totals["provisional"]==(8 if fault is None else int(fault in ("overrun","short_wait")))
                and totals["usage_unknown"]==int(fault in ("unavailable","unknown","invalid_response"))
                and totals["overruns"]==int(fault=="overrun"),"academic_fixture_accounting")
        scenarios[name]={**stats,**totals,"receipt_readback":True}
        if fault is None:
            rejected=0
            for mutation in ("order","usage","evidence","mode","binding"):
                altered=deepcopy(bundle)
                if mutation=="order":
                    altered["records"].reverse()
                elif mutation=="usage":
                    altered["records"][0]["usage"]["total_tokens"]+=1
                elif mutation=="evidence":
                    altered["records"][0]["decision"]["evidence_ids"]=["unbound"]
                elif mutation=="mode":
                    altered["mode"]="live"
                else:
                    altered["binding"]["run_id"]="999"
                try:
                    validate_rehearsal(altered,plan,prepared,batch,head)
                except ValidationError:
                    rejected+=1
                else:
                    raise ValidationError("academic_mutated_receipt_accepted")
            require(rejected==5,"academic_receipt_mutation")
    return {"mode":"academic_offline_transport_rehearsal","scenarios":scenarios,
            "receipt_mutations_rejected":rejected,"production_journal_writes":0,
            "provider_calls":0,"canonical_changes":0,"execution_authorized":False}
