"""One-shot academic runner. Only the exact reviewed owner push may enter.

A trusted external controller must reserve all attempts and atomically claim
this actual run. No GitHub write credential enters the runner. The only
provider key is read from stdin AFTER all checks. A lost run is never retried.
"""
from datetime import datetime,timezone
import json
from pathlib import Path
import time

from auditor.services.authorization import validate_approval, plan_from_approval
from auditor.services.authorization import MAX_CONFIG_BYTES, verify_activation, verify_claim_readback
from auditor.models.context import ExecutionContext
from auditor.services.authorization import require_execution_context
from auditor.services.publication import receipt_lines
from auditor.models.receipts import result_envelope
from auditor.services.execution import _run_batch, exact_plan
from auditor.models.contracts import ValidationError
from auditor.models.integrity import encode, require, utc
from auditor.adapters.catalog import configured_validator, load_active_catalog, check_destination
from auditor.services.owner import pilot_store
from auditor.services.planning import reconstruct
from auditor.adapters.transport import _bounded_post, KEY_PATTERN, _curl_version

CLAIM_WAIT_SECONDS=150

def wait_for_claim(store,before,binding,*,identity,experiment,clock=time.monotonic,sleep=time.sleep):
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
                                      observed_required=True,identity=identity,experiment=experiment)
        require(clock()<deadline,"academic_claim_timeout")
        return after,receipt
    raise ValidationError("academic_claim_timeout")

def preflight(plan, prepared, *, experiment, transport_run, deployment):
    """Check deterministic and mutable execution prerequisites without credentials."""
    exact_plan(plan, prepared,experiment=experiment)
    require((utc(plan["expires_at"])-datetime.now(timezone.utc)).total_seconds()>=experiment.profile.policy.max_batch_seconds,
            "academic_execution_window")
    catalog = load_active_catalog(deployment)
    approved = {}
    for p in prepared:
        v = p.validator
        configured = configured_validator(validator_id=v.id, model_id=v.model.id,
                    protocol_id=v.protocol_id, max_output=v.max_output, catalog=catalog)
        require(v == configured, "active_validator_configuration")
        check_destination(configured.provider, deployment=deployment)
        approved[p.identity["request_sha256"]] = configured
    _curl_version(transport_run)
    require((utc(plan["expires_at"])-datetime.now(timezone.utc)).total_seconds()>=experiment.profile.policy.max_batch_seconds,
            "academic_execution_window")
    return approved

def run(*,context,experiment,source_stream,verify_node,env,read_checkout,read_activation,read_event,read_key,emit,transport_run,clock,sleep):
    # No active configuration or launch authority exists for the retired pilot.
    # Only an independently reviewed external composition may supply context.
    require(type(context) is ExecutionContext,"execution_context_missing")
    store=pilot_store(configuration=context.storage,context=context,experiment=experiment)
    require_execution_context(context,store)
    identity=context.identity
    # Runtime consistency is verified using actual Git objects, not inputs.
    # A separate protected owner controller supplies the durable authorization.
    config=read_activation(identity.activation_path)
    require(0<len(config)<=MAX_CONFIG_BYTES,"academic_activation_config")
    obj=json.loads(config)
    require(set(obj)=={"approval","plan","reservation_commit"},"academic_activation_config")
    approval=validate_approval(obj["approval"],identity=identity,experiment=experiment)
    require(approval["revision"]==context.reviewed_revision,"execution_revision")
    plan=plan_from_approval(approval,identity=identity,experiment=experiment)
    require(encode(plan)==encode(obj["plan"]),"owner_approval_plan")
    event=read_event(env["GITHUB_EVENT_PATH"])
    checkout=read_checkout()
    report,prepared=reconstruct(experiment=experiment,source_stream=source_stream,verify_node=verify_node)
    experiment.verify_reconstruction(report)
    before=store.read_reservation(obj["reservation_commit"])
    binding=verify_activation(plan=plan,prepared=prepared,snapshot=before,config=config,
        env=env,raw_event=event,**checkout,approval=approval,identity=identity,experiment=experiment,
        deployment=context.deployment)
    preflight(plan, prepared, transport_run=transport_run,experiment=experiment,deployment=context.deployment)
    # Exclusive marker for this job; never recover/re-enter even if the
    # process dies before creating the SQLite ledger.
    work=Path(env["RUNNER_TEMP"])/("auditor-live-"+binding["run_id"])
    work.mkdir(mode=0o700,exist_ok=False)
    emit("AUDITOR-CLAIM-READY "+encode(binding).decode())
    after,claim=wait_for_claim(store,before,binding,identity=identity,clock=clock,sleep=sleep,experiment=experiment)
    require(store.read()==after,"academic_claim_changed")
    require((utc(plan["expires_at"])-datetime.now(timezone.utc)).total_seconds()>=experiment.profile.policy.max_batch_seconds,
            "academic_execution_window")
    approved = preflight(plan, prepared, transport_run=transport_run,experiment=experiment,deployment=context.deployment)
    require(store.read()==after,"academic_claim_changed")
    require((utc(plan["expires_at"])-datetime.now(timezone.utc)).total_seconds()>=experiment.profile.policy.max_batch_seconds,
            "academic_execution_window")
    # Shell passes the one named secret through stdin, not argv or env.
    raw=read_key()
    key=raw.decode("ascii")
    require(KEY_PATTERN.fullmatch(key),"transport_key")
    result=_run_batch(plan,prepared,{**binding,"claim_commit":claim["claim_commit"]},
        work/"attempts.sqlite3",post=lambda p:_bounded_post(p,key,run=transport_run,approved_validator=approved[p.identity["request_sha256"]],deployment=context.deployment),
        clock=clock,sleep=sleep,mode="academic_live",experiment=experiment)
    bundle=result_envelope(result)
    for line in receipt_lines(bundle,after[1]["batches"][-1],after[0],experiment=experiment):
        emit(line)
