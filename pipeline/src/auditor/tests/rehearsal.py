"""Isolated integration and historical reconstruction scenarios; never live authority."""
from auditor.adapters.transport import _bounded_post
from auditor.models.context import StoreConfiguration
from auditor.models.contracts import ValidationError
from auditor.models.integrity import HEX, digest, encode, require, utc
from auditor.models.receipts import BINDING, result_envelope
from auditor.models.reservation import initial
from auditor.services.execution import _execute_prepared
from auditor.storages.ledger import Ledger
from auditor.storages.store import GitReservationStore, StoreChecks
from auditor.services import authorization, planning, publication
from auditor.services.runner import preflight
from auditor.tests.fixtures import (
    ACTOR,
    BRANCH,
    EXPERIMENT,
    DEPLOYMENT,
    IDENTITY,
    FILE_ACTIVATION as ACTIVATION_FILE,
    JOB,
    PILOT_STORE_CHECKS,
    REF,
    REPOSITORY,
    RESERVED_TOKENS,
    SPACING_SECONDS,
    WORKFLOW,
    _curl_once,
    _fixture_store,
    _run_batch,
    _validate_bundle,
    activation_config,
    activation_message,
    candidate_claim,
    candidate_plan,
    envelope,
    exact_plan,
    historical_validators,
    make_plan,
    pilot_store,
    prepare_synthetic,
    validate_frozen_offline_bundle,
    validate_gate,
    verify_activation,
    verify_claim_readback,
)
from copy import deepcopy
from dataclasses import replace
from functools import partial
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import json
import os
import secrets
import tempfile

def simulate_batch(*, plan, prepared, journal_snapshot, reservation_commit,
                   activation_sha, event, ledger_path, mock_transport):
    """Run synthetic fixtures only; never retry or continue after uncertainty.

    The injected callback must be an offline fixture. No live adapter is
    supplied. The exclusive local ledger prevents re-entry on this path;
    production cross-run exactly-once launch is NOT established here.
    """
    binding = validate_gate(plan, prepared, journal_snapshot, reservation_commit,
                            activation_sha, event)
    return _simulate_claimed(plan, prepared, binding, ledger_path, mock_transport)

def _simulate_claimed(plan, prepared, binding, ledger_path, mock_transport):
    """Internal offline fixture executor; no public claim receipt entry point."""
    ledger = Ledger(ledger_path, plan, initialize=True)
    records = _execute_prepared(ledger, tuple(prepared), post=mock_transport,
        experiment=EXPERIMENT, before_attempt=lambda _: True, after_attempt=lambda: None)
    return {"mode":"offline_mock", "binding":binding, "records":records,
            "ledger":ledger.snapshot(), "canonical_changes":0}


def run_local_mock(*, store, plan, prepared, reservation_commit,
                   activation_sha, event, ledger_path, mock_transport):
    """Verify -> consume -> re-read -> execute, in the same trusted process.

    A failure after consumption burns the reservation. Never accept a
    recovered receipt or create a fresh claim to resume the same batch.
    This is not remote-runner authentication or an inference capability.
    """
    require(type(store) is GitReservationStore
            and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir(), "local_mock_only")
    # Freeze the caller's inputs before the claim; no mutable plan sharing.
    import json
    plan = json.loads(encode(plan))
    event = json.loads(encode(event))
    prepared = tuple(prepared)
    require(not Path(ledger_path).exists(), "mock_ledger_exists")
    before = store.read()
    binding = validate_gate(plan, prepared, before, reservation_commit,
                            activation_sha, event)
    claim = store.claim(plan=plan, prepared=prepared,
                        reservation_commit=reservation_commit,
                        activation_sha=activation_sha, event=event,
                        publication_approved=True)
    require(set(claim) == set(binding) | {"claim_commit", "claim_nonce", "state_sha256"}
            and all(claim[k] == v for k,v in binding.items()), "controller_claim_binding")
    head,state = store.read()
    require(head == claim["claim_commit"] and digest(encode(state)) == claim["state_sha256"],
            "controller_claim_readback")
    batch = state["batches"][-1]
    require(batch["plan_hash"] == binding["plan_sha256"]
            and batch["claim"]["reservation_commit"] == reservation_commit
            and batch["claim"]["activation_sha"] == activation_sha
            and batch["claim"]["run_id"] == event["run_id"]
            and batch["claim"]["nonce"] == claim["claim_nonce"],
            "controller_claim_binding")
    require(datetime.now(timezone.utc) < utc(plan["expires_at"]), "gate_expiry")
    result = _simulate_claimed(plan, prepared,
                               {**binding,"claim_commit":head},
                               ledger_path, mock_transport)
    return result


def simulate_full_batch(*, store, plan, prepared, reservation_commit,
                        activation_sha, event, ledger_path,
                        fault=None):
    """Consume claim, run hardcoded transport fixture, atomically finalize."""
    require(type(store) is GitReservationStore and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir() and not store.read_only,"local_mock_only")
    require(fault in (None,"unavailable","invalid_response","overrun"),"mock_fault")
    prepared=tuple(prepared)
    require(all(p==prepare_synthetic(p.validator.id) for p in prepared),
            "transport_synthetic_only")
    keys={p.validator.provider.endpoint for p in prepared}
    requests=[]
    def fixture(args,**kw):
        if "--version" in args:
            return SimpleNamespace(returncode=0,stdout=b"curl 8.4.0")
        require(args[-1] in keys,"mock_endpoint")
        raw=Path(args[args.index("--data-binary")+1][1:]).read_bytes()
        p=next(p for p in prepared if p.body==raw and p.validator.provider.endpoint==args[-1])
        requests.append(p.validator.id)
        path=Path(args[args.index("--output")+1])
        if fault=="unavailable":
            return SimpleNamespace(returncode=0,stdout=b"429")
        if fault=="invalid_response":
            path.write_bytes(b"not JSON")
        else:
            n=100000 if fault=="overrun" else 10
            response = envelope(p)
            response["usage"].update(prompt_tokens=n, total_tokens=n+20)
            path.write_bytes(encode(response))
        return SimpleNamespace(returncode=0,stdout=b"200")
    result=run_local_mock(store=store,plan=plan,prepared=prepared,
        reservation_commit=reservation_commit,activation_sha=activation_sha,
        event=event,ledger_path=ledger_path,
        mock_transport=lambda p:_curl_once(p,"fixture-only-not-a-real-key",run=fixture))
    receipt=store.finalize_mock(result,expected_head=result["binding"]["claim_commit"])
    readback=store.read_result(receipt["bundle_sha256"])
    require(readback["records"]==result["records"],"mock_result_readback")
    return {"mode":"offline_mock","fixture_calls":requests,"inference_calls":0,
        "receipt":receipt,"records":readback["records"],"canonical_changes":0}


def rehearse_transport(plan,prepared,binding,ledger_path,*,fault=None,
                       experiment=EXPERIMENT, deployment=None):
    """Hardcoded fake curl subprocess, no external callbacks or network."""
    require(fault in (None,"unavailable","unknown","invalid_response","overrun","short_wait"),
            "academic_fixture_fault")
    prepared=tuple(prepared)
    exact_plan(plan,prepared,experiment=experiment)
    validators=experiment.historical_validators()
    calls=[]
    waits=[]
    simulated=[0.0]
    def sleep(seconds):
        waits.append(seconds)
        simulated[0]+=seconds if fault!="short_wait" else seconds-1
    def fixture(args,**kw):
        if "--version" in args:
            return SimpleNamespace(returncode=0,stdout=b"curl 8.4.0")
        raw=Path(args[args.index("--data-binary")+1][1:]).read_bytes()
        p=next(p for p in prepared if p.body==raw and p.validator.provider.endpoint==args[-1])
        require(args[-1]==validators[p.validator.id].provider.endpoint,
                "academic_fixture_endpoint")
        calls.append(p.identity["request_sha256"])
        simulated[0]+=2
        if fault=="unavailable":
            return SimpleNamespace(returncode=0,stdout=b"429")
        if fault=="unknown":
            return SimpleNamespace(returncode=28,stdout=b"")
        out=Path(args[args.index("--output")+1])
        n=100000 if fault=="overrun" else 10
        decision={"relation":"equivalent","grade_comparison":"same_or_overlapping",
                  "rationale":"OFFLINE FIXTURE ONLY; not a scientific conclusion.",
                  "wa_components":["fixture"],"va_components":["fixture"],
                  "evidence_ids":list(p.primary_ids)}
        response = envelope(p, decision)
        response["usage"].update(prompt_tokens=n, total_tokens=n+20)
        out.write_bytes(b"invalid" if fault=="invalid_response" else encode(response))
        return SimpleNamespace(returncode=0,stdout=b"200")
    # Historical replay uses the frozen manifest; prospective rehearsals
    # additionally exercise the independently pinned admission context.
    if deployment is not None:
        preflight(plan,prepared,experiment=experiment,transport_run=fixture,
                  deployment=deployment)
    result=_run_batch(plan,prepared,binding,ledger_path,experiment=experiment,
        post=lambda p:_bounded_post(p,"fixture-only-not-a-real-key",run=fixture,approved_validator=validators[p.validator.id]),
        clock=lambda:simulated[0],sleep=sleep)
    return result,{"fixture_calls":len(calls),"waits":waits,"simulated_elapsed_seconds":simulated[0],
                   "provider_calls":0,"execution_authorized":False}


def reserve_frozen_local(store, plan, prepared, *, expected_head, experiment=EXPERIMENT):
    """Recompute the exact candidate plan before writing to a fixture only."""
    require(type(store) is GitReservationStore and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir() and not store.read_only,
            "academic_reservation_local_only")
    prepared = tuple(prepared)
    expected = candidate_plan(prepared, activation_id=plan["activation_id"],
        approval_ref=plan["approval_ref"], revision=plan["revision"],
        expires_at=plan["expires_at"], rights_ref=plan["rights_ref"], experiment=experiment)
    require(encode(expected) == encode(plan), "academic_plan_binding")
    return store.reserve(expected, prepared, expected_head=expected_head,
                         publication_approved=True)

def verify_local_reservation(prepared, *, revision):
    prepared = tuple(prepared)
    expiry = (datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat()
    def plan(activation):
        return candidate_plan(prepared, activation_id=activation,
            approval_ref="offline-rehearsal-not-authorized", revision=revision,
            expires_at=expiry, rights_ref="offline-rehearsal-not-authorized")
    approved = plan("academic-local-rehearsal")
    with tempfile.TemporaryDirectory(prefix="ygg-academic-journal-") as directory:
        root = Path(directory)/"journal.git"
        root.mkdir()
        store = _fixture_store(root)
        head, before = store.read()
        require(head == store.genesis and before == initial(), "academic_fixture_genesis")
        receipt = reserve_frozen_local(store, approved, prepared, expected_head=head)
        # New controller instance and full Git history validation.
        reopened = pilot_store(remote=root, genesis=store.genesis)
        new_head, state = reopened.read()
        require(new_head == receipt["reservation_commit"]
                and digest(encode(state)) == receipt["state_sha256"]
                and len(state["batches"]) == 1, "academic_reservation_readback")
        batch = state["batches"][0]
        require(batch["attempts"] == approved["attempts"]
                and batch["plan_hash"] == digest(encode(approved))
                and "claim" not in batch and "result" not in batch
                and sum(a["reserved_tokens"] for a in batch["attempts"]) == RESERVED_TOKENS,
                "academic_reservation_readback")
        try:
            reserve_frozen_local(reopened, plan("academic-local-replay"), prepared,
                                 expected_head=new_head)
        except ValidationError as exc:
            require(str(exc) == "cross_activation_duplicate", "academic_replay_failure")
        else:
            raise ValidationError("academic_replay_not_rejected")
        require(reopened.read() == (new_head,state), "academic_replay_mutated_state")
        return {"mode":"isolated_local_git_rehearsal", "attempts":8,
                "reserved_tokens":RESERVED_TOKENS, "readback_verified":True,
                "cross_activation_replay_rejected":True, "claim_created":False,
                "provider_calls":0, "production_journal_writes":0,
                "canonical_changes":0, "execution_authorized":False}

def claim_frozen_local(store, *, plan, prepared, config, env, raw_event,
                       head, parents, message, changes, experiment=EXPERIMENT,
                       identity=IDENTITY, deployment=DEPLOYMENT):
    """Exercise the exact claim CAS on a local fixture only."""
    require(type(store) is GitReservationStore and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir() and not store.read_only,
            "academic_claim_local_only")
    before=store.read()
    binding=verify_activation(plan=plan, prepared=prepared, snapshot=before,
        config=config, env=env, raw_event=raw_event, head=head, parents=parents,
        message=message, changes=changes, experiment=experiment, identity=identity,
        deployment=deployment)
    nonce=secrets.token_hex(32)
    def transition(current, previous):
        require((current,previous)==before,"store_stale_head")
        candidate=candidate_claim(previous,binding=binding,nonce=nonce,experiment=experiment)
        return candidate,None,None
    _,sha,state_hash=store._publish_transition(expected_head=before[0],
        publication_approved=True,build=transition,message="Consume local academic rehearsal claim")
    result=verify_claim_readback(before=before,after=store.read(),binding=binding,nonce=nonce,
                                 experiment=experiment,identity=identity)
    require(result["claim_commit"]==sha and result["state_sha256"]==state_hash,
            "academic_claim_readback")
    return result

def verify_local_claim(prepared, *, revision, transport=False, publication=False,
                       experiment=EXPERIMENT, identity=IDENTITY, deployment=DEPLOYMENT,
                       factory=pilot_store, review_active_catalog=False):
    """Use real frozen request identities with explicitly fabricated runner facts."""
    prepared=tuple(prepared)
    count=experiment.profile.policy.max_requests
    window=experiment.profile.policy.max_batch_seconds+300 if review_active_catalog else 600
    plan=candidate_plan(prepared,activation_id="academic-local-claim-rehearsal",
        approval_ref="offline-rehearsal-not-authorized", revision=revision,
        expires_at=(datetime.now(timezone.utc)+timedelta(seconds=window)).isoformat(),
        rights_ref="offline-rehearsal-not-authorized",experiment=experiment)
    with tempfile.TemporaryDirectory(prefix="ygg-academic-claim-") as directory:
        root=Path(directory)/"journal.git"
        root.mkdir()
        store=_fixture_store(root,factory=factory)
        reservation=reserve_frozen_local(store,plan,prepared,expected_head=store.genesis,
            experiment=experiment)["reservation_commit"]
        activation="b"*64
        message=activation_message(plan,reservation)
        env=dict(GITHUB_ACTIONS="true",RUNNER_ENVIRONMENT="github-hosted",
            GITHUB_REPOSITORY=identity.repository,GITHUB_REF=identity.ref,GITHUB_EVENT_NAME="push",
            GITHUB_ACTOR=identity.actor,GITHUB_TRIGGERING_ACTOR=identity.actor,GITHUB_RUN_ATTEMPT="1",
            GITHUB_WORKFLOW_REF=identity.workflow,GITHUB_WORKFLOW_SHA=activation,
            GITHUB_SHA=activation,GITHUB_RUN_ID="123",GITHUB_JOB=identity.job_key)
        event=dict(ref=identity.ref,repository={"full_name":identity.repository},sender={"login":identity.actor},
            created=False,deleted=False,forced=False,before=revision,after=activation,
            head_commit={"id":activation,"message":message})
        args=dict(plan=plan,prepared=prepared,config=activation_config(plan,reservation),
            env=env,raw_event=event,head=activation,parents=[revision],message=message,
            changes=["A\t"+identity.activation_path],experiment=experiment,
            identity=identity,deployment=deployment)
        before=store.read()
        # A second activation must not reserve the identical requests.
        if review_active_catalog:
            replay=dict(plan,activation_id="academic-local-duplicate-rehearsal")
            try:
                reserve_frozen_local(store,replay,prepared,
                    expected_head=before[0],experiment=experiment)
            except ValidationError as exc:
                require(str(exc)=="cross_activation_duplicate","academic_replay_failure")
            else:
                raise ValidationError("academic_replay_not_rejected")
            require(store.read()==before,"academic_replay_mutated_state")
        rejected=0
        for mutation in (
            dict(env=dict(env,GITHUB_RUN_ATTEMPT="2")),
            dict(env=dict(env,GITHUB_JOB="verify")),
            dict(env=dict(env,GITHUB_WORKFLOW_REF="other")),
            dict(changes=["A\t"+identity.activation_path,"M\tpipeline/src/auditor/transport.py"]),
            dict(config=args["config"]+b" ")):
            try:
                claim_frozen_local(store,**{**args,**mutation})
            except ValidationError:
                rejected+=1
            else:
                raise ValidationError("academic_invalid_activation_accepted")
            require(store.read()==before,"academic_rejection_mutated_state")
        receipt=claim_frozen_local(store,**args)
        reopened=factory(remote=root,genesis=store.genesis)
        after=reopened.read()
        require(receipt["claim_commit"]==after[0]
                and receipt["execution_authorized"] is False,"academic_claim_readback")
        try:
            claim_frozen_local(reopened,**args)
        except ValidationError:
            require(reopened.read()==after,"academic_replay_mutated_state")
        else:
            raise ValidationError("academic_claim_replay")
        reviewed = deployment if review_active_catalog else None
        if transport and (not publication or review_active_catalog):
            result=verify_transport_rehearsal(plan,prepared,after,receipt,directory,
                experiment=experiment,deployment=reviewed)
            require(reopened.read()==after,"academic_fixture_journal_mutation")
            if not publication:
                return result
        if publication:
            report=verify_atomic_publication(store,plan,prepared,receipt,directory,
                experiment=experiment,deployment=reviewed)
            if review_active_catalog and transport:
                report["transport_rehearsal"]=result
                report["invalid_activations_rejected"]=rejected
                report["claim_replay_rejected"]=True
                report["cross_activation_replay_rejected"]=True
            return report
        return {"mode":"isolated_local_claim_rehearsal","attempts":count,
            "claim_readback_verified":True,"invalid_activations_rejected":rejected,
            "claim_replay_rejected":True,"runner_metadata":"fabricated_fixture",
            "provider_calls":0,"production_journal_writes":0,
            "canonical_changes":0,"execution_authorized":False}


def validate_rehearsal(bundle,plan,prepared,batch,claim_commit,*,experiment=EXPERIMENT):
    exact_plan(plan,prepared,experiment=experiment)
    require(batch["plan_hash"]==digest(encode(plan)) and batch["attempts"]==plan["attempts"],
            "academic_result_plan")
    return _validate_bundle(bundle,batch,claim_commit,
        academic_prepared={p.identity["request_sha256"]:p for p in prepared},experiment=experiment)

def save_rehearsal(result,plan,prepared,batch,claim_commit,root,*,experiment=EXPERIMENT):
    bundle=json.loads(encode(result_envelope(result)))
    totals=validate_rehearsal(bundle,plan,prepared,batch,claim_commit,experiment=experiment)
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
            and validate_rehearsal(json.loads(readback),plan,prepared,batch,claim_commit,experiment=experiment)==totals,
            "academic_result_readback")
    return bundle,totals

def verify_transport_rehearsal(plan,prepared,snapshot,claim,root,*,experiment=EXPERIMENT,deployment=None):
    head,state=snapshot
    batch=state["batches"][-1]
    binding={k:claim[k] for k in BINDING}
    require(head==binding["claim_commit"] and claim["execution_authorized"] is False,
            "academic_fixture_claim")
    count=experiment.profile.policy.max_requests
    spacing=experiment.profile.policy.spacing_seconds
    scenarios={}
    for fault in (None,"unavailable","unknown","invalid_response","overrun","short_wait"):
        name=fault or "success"
        result,stats=rehearse_transport(plan,prepared,binding,Path(root)/(name+".sqlite3"),fault=fault,
                                        experiment=experiment,deployment=deployment)
        bundle,totals=save_rehearsal(result,plan,prepared,batch,head,root,experiment=experiment)
        expected=count if fault is None else 1
        require(stats["fixture_calls"]==expected and totals["attempted"]==expected
                and totals["not_run"]==count-expected,"academic_fixture_stop")
        require(stats["waits"]==([spacing]*(count-1) if fault is None else
                [spacing] if fault=="short_wait" else []),"academic_fixture_pacing")
        require(totals["provisional"]==(count if fault is None else int(fault in ("overrun","short_wait")))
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
                    validate_rehearsal(altered,plan,prepared,batch,head,experiment=experiment)
                except ValidationError:
                    rejected+=1
                else:
                    raise ValidationError("academic_mutated_receipt_accepted")
            require(rejected==5,"academic_receipt_mutation")
    return {"mode":"academic_offline_transport_rehearsal","scenarios":scenarios,
            "receipt_mutations_rejected":rejected,"production_journal_writes":0,
            "provider_calls":0,"canonical_changes":0,"execution_authorized":False}


class AcademicFixtureStore(GitReservationStore):
    def __init__(self, *, remote, genesis, experiment=EXPERIMENT, checks=PILOT_STORE_CHECKS, ref=REF):
        require(isinstance(remote,Path) and remote.is_absolute() and remote.is_dir(),
                "academic_publication_local_only")
        self.experiment=experiment
        super().__init__(checks=checks,
            configuration=StoreConfiguration(remote,ref,genesis))

    def _validate_result(self,bundle,batch,claim_commit):
        require(Path(self.remote).is_absolute() and Path(self.remote).is_dir(),
                "academic_publication_local_only")
        return validate_frozen_offline_bundle(bundle,batch,claim_commit,experiment=self.experiment)

    def finalize_rehearsal(self,result,plan,prepared,*,expected_head):
        require(Path(self.remote).is_absolute() and Path(self.remote).is_dir()
                and not self.read_only,"academic_publication_local_only")
        require(isinstance(expected_head,str) and HEX.fullmatch(expected_head),
                "store_expected_head")
        def transition(head, previous):
            require(bool(previous["batches"]),"result_claim")
            batch=previous["batches"][-1]
            require("claim" in batch and "result" not in batch,"result_already_finalized")
            bundle=json.loads(encode(result_envelope(result)))
            totals=validate_rehearsal(bundle,plan,prepared,batch,head,experiment=self.experiment)
            require(self._validate_result(bundle,batch,head)==totals,"academic_result_metadata")
            now=datetime.now(timezone.utc)
            require(now>=utc(batch["claim"]["claimed_at"])
                and all(row["finished_at"] is None or utc(row["finished_at"])<=now
                        for row in bundle["ledger"]),"result_time")
            pointer={"claim_commit":head,"bundle_sha256":digest(encode(bundle)),
                     "recorded_at":now.isoformat(),"totals":totals}
            candidate=json.loads(encode(previous))
            candidate["batches"][-1]["result"]=pointer
            return candidate,bundle,pointer
        pointer,sha,state_hash=self._publish_transition(expected_head=expected_head,
            publication_approved=True,build=transition,message="Finalize OFFLINE academic fixture only")
        return {"result_commit":sha,"state_sha256":state_hash,**pointer}

def verify_atomic_publication(store,plan,prepared,claim,root,*,experiment=EXPERIMENT,deployment=None):
    require(type(store) is GitReservationStore and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir(),"academic_publication_local_only")
    root=Path(root)
    head,state=store.read()
    binding={k:claim[k] for k in BINDING}
    require(head==binding["claim_commit"] and claim["execution_authorized"] is False,
            "academic_fixture_claim")
    count=experiment.profile.policy.max_requests
    result,stats=rehearse_transport(plan,prepared,binding,root/"atomic.sqlite3",
        experiment=experiment,deployment=deployment)
    fixture=AcademicFixtureStore(remote=Path(store.remote),genesis=store.genesis,
        experiment=experiment,checks=store.checks,ref=store.ref)
    altered=deepcopy(result)
    altered["records"][0]["identity"]["request_sha256"]="0"*64
    try:
        fixture.finalize_rehearsal(altered,plan,prepared,expected_head=head)
    except ValidationError:
        require(fixture.read()==(head,state),"academic_invalid_result_mutation")
    else:
        raise ValidationError("academic_invalid_result_accepted")
    receipt=fixture.finalize_rehearsal(result,plan,prepared,expected_head=head)
    reopened=AcademicFixtureStore(remote=Path(store.remote),genesis=store.genesis,
        experiment=experiment,checks=store.checks,ref=store.ref)
    new,after=reopened.read()
    require(new==receipt["result_commit"] and digest(encode(after))==receipt["state_sha256"],
            "academic_atomic_readback")
    persisted=reopened.read_result(receipt["bundle_sha256"])
    require(persisted==result_envelope(result)
            and receipt["totals"]["provisional"]==stats["fixture_calls"]==count,
            "academic_atomic_readback")
    try:
        reopened.finalize_rehearsal(result,plan,prepared,expected_head=head)
    except ValidationError as exc:
        require(str(exc)=="store_stale_head","academic_publication_replay")
    else:
        raise ValidationError("academic_publication_replay")
    require(reopened.read()==(new,after),"academic_replay_mutation")
    # Ordinary store must reject this journal rather than treating fake
    # academic decisions as provider evidence, even on the same local remote.
    try:
        store.read()
    except ValidationError as exc:
        require(str(exc)=="result_mock_only","academic_fixture_isolation")
    else:
        raise ValidationError("academic_fixture_isolation")
    return {"mode":"isolated_atomic_academic_publication","attempts":count,
        "fixture_calls":count,"atomic_pointer_and_bundle":True,"fresh_reader_verified":True,
        "tampered_result_rejected":True,"publication_replay_rejected":True,
        "ordinary_store_rejected_fixture":True,"provider_calls":0,
        "production_journal_writes":0,"canonical_changes":0,"execution_authorized":False}


def verify_prospective_rehearsal(experiment, prepared, *, deployment):
    """Exercise the current profile locally; never enable its live execution."""
    require(experiment.profile.historical is None, "prospective_profile_required")
    # Fabricated trust anchors are used only with local fake transport.
    deployment = replace(deployment, profile_blob=experiment.profile.profile_blob,
        credential_ref=experiment.profile.validators[0].provider.key_name)
    # Distinct fabricated identity and a freshly initialized local-only journal.
    identity=replace(IDENTITY, repository="fixture/rehearsal", ref="refs/heads/offline",
        actor="fixture", workflow_path=".github/workflows/offline.yml", workflow_id=1,
        workflow_name="Offline rehearsal", job_key="fixture", job_name="Offline fixture",
        activation_path="data/offline-activation.json")
    checks=StoreChecks(
        partial(planning.validate_identity,experiment=experiment),
        partial(planning.reserve_batch,experiment=experiment),
        partial(authorization.validate_gate,experiment=experiment,identity=identity),
        partial(publication.validate_bundle,experiment=experiment),
        partial(publication.build_bundle,experiment=experiment),
        partial(publication.result_pointer,experiment=experiment))
    def factory(*,remote,genesis):
        require(isinstance(remote,Path) and remote.is_absolute() and remote.is_dir(),
                "academic_fixture_local_only")
        return GitReservationStore(checks=checks,
            configuration=StoreConfiguration(remote,"refs/heads/offline-rehearsal",genesis))
    return verify_local_claim(prepared,revision="a"*64,transport=True,publication=True,
        experiment=experiment,identity=identity,deployment=deployment,
        factory=factory,review_active_catalog=True)
