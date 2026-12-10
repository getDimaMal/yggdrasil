"""One-shot academic runner. Only the exact reviewed owner push may enter.

A trusted external controller must reserve all attempts and atomically claim
this actual run. No GitHub write credential enters the runner. The only
provider key is read from stdin AFTER all checks. A lost run is never retried.
"""
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from auditor.runtime.authorization import validate_approval, plan_from_approval
from auditor.runtime.authorization import MAX_CONFIG_BYTES, verify_activation, verify_claim_readback
from auditor.runtime.context import require_execution_context
from auditor.runtime.publication import LIVE_SCHEMA as SCHEMA, receipt_lines
from auditor.protocols.wa_va_multi_agent_v1 import verify_reconstruction
from auditor.runtime.execution import _run_batch, MAX_BATCH_SECONDS, exact_plan
from auditor.contracts import ValidationError
from auditor.integrity import encode, require, utc, HEX
from auditor.providers.catalog import configured_validator, load_active_catalog, check_destination
from auditor.runtime.controller import pilot_store
from auditor.runtime.planning import reconstruct
from auditor.runtime.authorization import MAX_EVENT_BYTES
from auditor.providers.transport import _bounded_post, KEY_PATTERN, _curl_version

def git(*args):
    try:
        p = subprocess.run(["git",*args], capture_output=True, check=False, timeout=30)
    except (OSError,subprocess.TimeoutExpired):
        raise ValidationError("runtime_git_error") from None
    require(p.returncode == 0, "runtime_git_error")
    return p.stdout.decode().strip()

CLAIM_WAIT_SECONDS=150

def wait_for_claim(store,before,binding,*,identity,clock=time.monotonic,sleep=time.sleep):
    deadline=clock()+CLAIM_WAIT_SECONDS
    while clock()<deadline:
        after=store.read()
        if after==before:
            sleep(3)
            continue
        require(bool(after[1]["batches"]),"academic_claim_missing")
        c=after[1]["batches"][-1].get("claim")
        require(isinstance(c,dict),"academic_claim_missing")
        receipt=verify_claim_readback(before=before,after=after,binding=binding,nonce=c["nonce"],
                                      observed_required=True,identity=identity)
        require(clock()<deadline,"academic_claim_timeout")
        return after,receipt
    raise ValidationError("academic_claim_timeout")

def reservation_snapshot(store,expected):
    """Read the exact reserved parent even if the owner already claimed this run.

    Only the current reservation or its immediate child is admissible;
    all ancestry and state transitions are checked by the protected store.
    The later claim check still binds the actual run and prevents reuse.
    """
    require(isinstance(expected,str) and HEX.fullmatch(expected),"gate_journal_head")
    with tempfile.TemporaryDirectory() as directory:
        head,state=store._load(directory)
        if head==expected:
            return head,state
        require(store._git(directory,"rev-list","--parents","-n","1",head).decode().split()
                ==[head,expected],"gate_journal_head")
        before=store._state(directory,expected)
        require(bool(state["batches"]) and "claim" in state["batches"][-1]
                and "result" not in state["batches"][-1]
                and "closure" not in state["batches"][-1],"academic_claim_missing")
        return expected,before

def preflight(plan, prepared):
    """Check deterministic and mutable execution prerequisites without credentials."""
    exact_plan(plan, prepared)
    require((utc(plan["expires_at"])-datetime.now(timezone.utc)).total_seconds()>=MAX_BATCH_SECONDS,
            "academic_execution_window")
    catalog = load_active_catalog()
    approved = {}
    for p in prepared:
        v = p.validator
        configured = configured_validator(validator_id=v.id, model_id=v.model.id,
                    protocol_id=v.protocol_id, max_output=v.max_output, catalog=catalog)
        require(v == configured, "active_validator_configuration")
        check_destination(configured.provider)
        approved[p.identity["request_sha256"]] = configured
    _curl_version(subprocess.run)
    require((utc(plan["expires_at"])-datetime.now(timezone.utc)).total_seconds()>=MAX_BATCH_SECONDS,
            "academic_execution_window")
    return approved

def main(*,context=None):
    # No active configuration or launch authority exists for the retired pilot.
    # Only an independently reviewed external composition may supply context.
    from auditor.runtime.context import ExecutionContext
    require(type(context) is ExecutionContext,"execution_context_missing")
    store=pilot_store(configuration=context.storage,context=context)
    require_execution_context(context,store)
    identity=context.identity
    # Runtime consistency is verified using actual Git objects, not inputs.
    # A separate protected owner controller supplies the durable authorization.
    config=Path(identity.activation_path).read_bytes()
    require(0<len(config)<=MAX_CONFIG_BYTES,"academic_activation_config")
    obj=json.loads(config)
    require(set(obj)=={"approval","plan","reservation_commit"},"academic_activation_config")
    approval=validate_approval(obj["approval"],identity=identity)
    require(approval["revision"]==context.reviewed_revision,"execution_revision")
    plan=plan_from_approval(approval,identity=identity)
    require(encode(plan)==encode(obj["plan"]),"owner_approval_plan")
    path=Path(os.environ["GITHUB_EVENT_PATH"])
    require(path.is_file() and path.stat().st_size<=MAX_EVENT_BYTES,"runtime_event_file")
    event=json.loads(path.read_bytes())
    lineage=git("rev-list","--parents","-n","1","HEAD").split()
    require(len(lineage)==2 and not git("status","--porcelain"),"runtime_dirty_checkout")
    changes=git("diff-tree","--no-commit-id","--name-status","-r",lineage[1],lineage[0]).splitlines()
    message=git("show","-s","--format=%B","HEAD")
    report,prepared=reconstruct(groq_pilot=True)
    verify_reconstruction(report)
    before=reservation_snapshot(store,obj["reservation_commit"])
    binding=verify_activation(plan=plan,prepared=prepared,snapshot=before,config=config,
        env=os.environ,raw_event=event,head=lineage[0],parents=lineage[1:],
        message=message,changes=changes,approval=approval,identity=identity)
    preflight(plan, prepared)
    # Exclusive marker for this job; never recover/re-enter even if the
    # process dies before creating the SQLite ledger.
    work=Path(os.environ["RUNNER_TEMP"])/("auditor-live-"+binding["run_id"])
    work.mkdir(mode=0o700,exist_ok=False)
    print("YGG046-CLAIM-READY "+encode(binding).decode(),flush=True)
    after,claim=wait_for_claim(store,before,binding,identity=identity)
    require(store.read()==after,"academic_claim_changed")
    require((utc(plan["expires_at"])-datetime.now(timezone.utc)).total_seconds()>=MAX_BATCH_SECONDS,
            "academic_execution_window")
    approved = preflight(plan, prepared)
    require(store.read()==after,"academic_claim_changed")
    require((utc(plan["expires_at"])-datetime.now(timezone.utc)).total_seconds()>=MAX_BATCH_SECONDS,
            "academic_execution_window")
    # Shell passes the one named secret through stdin, not argv or env.
    raw=sys.stdin.buffer.read(513)
    key=raw.decode("ascii")
    require(KEY_PATTERN.fullmatch(key),"transport_key")
    result=_run_batch(plan,prepared,{**binding,"claim_commit":claim["claim_commit"]},
        work/"attempts.sqlite3",post=lambda p:_bounded_post(p,key,run=subprocess.run,approved_validator=approved[p.identity["request_sha256"]]),
        clock=time.monotonic,sleep=time.sleep,mode="academic_live")
    bundle={"schema":SCHEMA,**result}
    for line in receipt_lines(bundle,after[1]["batches"][-1],after[0]):
        print(line,flush=True)

if __name__=="__main__":
    try:
        main()
    except Exception:
        # Never emit exceptions containing input, credentials, raw replies
        # or provider diagnostics. The full batch remains reserved.
        raise SystemExit("academic_live_runner_stopped") from None
