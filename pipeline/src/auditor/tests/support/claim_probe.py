"""One-time synthetic claim probe; no provider transport or production writes."""
import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import time

from auditor.adapters import ValidationError, prepare_synthetic, encode, digest
from auditor.execution import activation_message, validate_gate, _simulate_claimed
from auditor.store import GitReservationStore, GENESIS
from auditor.ledger import make_plan, require, utc
from auditor.runtime import git, verify_context, MAX_EVENT_BYTES

FILE = "pipeline/.claim-probe.json"

def verify_claim(plan, prepared, reservation, context, event, snapshot):
    head,state = snapshot
    require(len(state["batches"]) == 1,"probe_batch")
    batch = state["batches"][0]
    require("claim" in batch,"probe_claim_missing")
    claim = batch["claim"]
    prior = copy.deepcopy(state)
    del prior["batches"][0]["claim"]
    binding = validate_gate(plan,prepared,(reservation,prior),reservation,
                            context["revision"],event)
    require(head != reservation and claim["reservation_commit"] == reservation
            and claim["activation_sha"] == context["revision"]
            and claim["run_id"] == context["run_id"],"probe_claim_binding")
    require(utc(claim["claimed_at"]) <= datetime.now(timezone.utc) < utc(plan["expires_at"]),
            "probe_expiry")
    return {**binding,"claim_commit":head}

def main():
    config=json.loads(Path(FILE).read_bytes())
    require(set(config)=={"plan","reservation_commit"},"probe_config")
    plan,reservation=config["plan"],config["reservation_commit"]
    prepared=[prepare_synthetic("groq")]
    expected=make_plan(activation_id="ygg-046-claim-probe",approval_ref="synthetic-probe-only",
        revision=plan["revision"],expires_at=plan["expires_at"],prepared=prepared,
        reservations={prepared[0].identity["request_sha256"]:10000},
        provider_budgets={"groq":{"requests":1,"tokens":10000}},rights_ref="synthetic-fixture-only")
    require(encode(plan)==encode(expected),"probe_plan")
    path=Path(os.environ["GITHUB_EVENT_PATH"])
    require(path.is_file() and path.stat().st_size<=MAX_EVENT_BYTES,"runtime_event_file")
    raw=json.loads(path.read_bytes())
    lineage=git("rev-list","--parents","-n","1","HEAD").split()
    context=verify_context(os.environ,raw,head=lineage[0],parents=lineage[1:],
        message=git("show","-s","--format=%B","HEAD"),
        expected_message=activation_message(plan,reservation))
    require(os.environ.get("GITHUB_JOB")=="verify" and not git("status","--porcelain"),
            "probe_context")
    event=dict(repository=os.environ["GITHUB_REPOSITORY"],ref=os.environ["GITHUB_REF"],
        actor=os.environ["GITHUB_ACTOR"],event_name="push",run_attempt=1,
        before=raw["before"],after=raw["after"],message=raw["head_commit"]["message"],
        run_id=context["run_id"])
    require(GitReservationStore().read()[0]==GENESIS,"probe_production_journal")
    store=GitReservationStore(probe=True)
    deadline=time.monotonic()+150
    while time.monotonic()<deadline:
        snapshot=store.read()
        if snapshot[0]==reservation:
            time.sleep(3)
            continue
        binding=verify_claim(plan,prepared,reservation,context,event,snapshot)
        break
    else:
        raise ValidationError("probe_timeout")
    calls=[]
    def fixture(p):
        calls.append(p.provider.validator_id)
        return encode({"model":p.provider.model,"choices":[{"finish_reason":"stop","message":{
            "content":json.dumps({"relation":"equivalent","grade_comparison":"same_or_overlapping",
              "rationale":"Both require addition.","wa_components":["addition"],
              "va_components":["addition"],"evidence_ids":["A","B"]})}}],
            "usage":{"prompt_tokens":10,"completion_tokens":20,"total_tokens":30}})
    with tempfile.TemporaryDirectory() as tmp:
        result=_simulate_claimed(plan,prepared,binding,Path(tmp)/"fixture.sqlite3",fixture)
    require(calls==["groq"] and result["records"][0]["status"]=="provisional",
            "probe_mock_result")
    require(GitReservationStore().read()[0]==GENESIS,"probe_production_journal")
    print(json.dumps({**binding,"mode":"synthetic_claim_probe","mock_calls":len(calls),
        "inference_calls":0,"runner_journal_writes":0,"production_journal_writes":0,
        "execution_authorized":False},sort_keys=True))

if __name__=="__main__":
    try:
        main()
    except (ValidationError,ValueError,KeyError,TypeError,AttributeError,OSError,IndexError):
        raise SystemExit("synthetic_claim_probe_failed") from None
