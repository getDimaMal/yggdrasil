"""Isolated integration and reconstruction scenarios; never live authority."""
from auditor.adapters.transport import _bounded_post
from auditor.tests.fixtures import RUNTIME, MOCK_EXPERIMENT, BatchCurlFixture, reserve_local, claim_local, finalize_local_mock, validate_mock_gate, approval_record
from auditor.models.infrastructure import JournalConfiguration
from auditor.models.integrity import ValidationError
from auditor.models.integrity import HEX, digest, encode, require, utc
from auditor.models.receipts import BINDING, result_envelope
from auditor.models.journal import initial_state
from auditor.services.execution import _execute_prepared
from auditor.storage.ledger import AttemptLedger
from auditor.storage.journal import GitJournal, JournalChecks
from auditor.services import authorization, planning, publication, execution
from auditor.services.runner import preflight
from auditor.services.owner import journal_checks
from auditor.tests.fixtures import ACTOR, BRANCH, EXPERIMENT, DEPLOYMENT, IDENTITY, FILE_ACTIVATION as ACTIVATION_FILE, JOB, REVIEWED_JOURNAL_CHECKS, REF, REPOSITORY, RESERVED_TOKENS, SPACING_SECONDS, WORKFLOW, post_synthetic, init_local_journal, envelope, local_journal
from copy import deepcopy
from dataclasses import replace
from functools import partial
from datetime import datetime, timedelta, timezone
from pathlib import Path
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
    binding = validate_mock_gate(plan, prepared, journal_snapshot, reservation_commit,
                            activation_sha, event, experiment=MOCK_EXPERIMENT, identity=IDENTITY)
    return _simulate_claimed(plan, prepared, binding, ledger_path, mock_transport)

def _simulate_claimed(plan, prepared, binding, ledger_path, mock_transport):
    """Internal offline fixture executor; no public claim receipt entry point."""
    ledger = AttemptLedger(ledger_path, plan, initialize=True)
    records = _execute_prepared(ledger, tuple(prepared), post=mock_transport,
        experiment=EXPERIMENT, before_attempt=lambda _: True, after_attempt=lambda: None)
    return {"mode":"mock", "binding":binding, "records":records,
            "ledger":ledger.snapshot(), "canonical_changes":0}


def run_local_mock(*, store, plan, prepared, reservation_commit,
                   activation_sha, event, ledger_path, mock_transport):
    """Verify -> consume -> re-read -> execute, in the same trusted process.

    A failure after consumption burns the reservation. Never accept a
    recovered receipt or create a fresh claim to resume the same batch.
    This is not remote-runner authentication or an inference capability.
    """
    require(type(store) is GitJournal
            and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir(), "local_mock_only")
    # Freeze the caller's inputs before the claim; no mutable plan sharing.
    import json
    plan = json.loads(encode(plan))
    event = json.loads(encode(event))
    prepared = tuple(prepared)
    require(not Path(ledger_path).exists(), "mock_ledger_exists")
    before = store.read()
    binding = validate_mock_gate(plan, prepared, before, reservation_commit,
                            activation_sha, event, experiment=MOCK_EXPERIMENT, identity=IDENTITY)
    claim = claim_local(store, plan=plan, prepared=prepared,
                        reservation_commit=reservation_commit,
                        activation_sha=activation_sha, event=event,
                        publication_approved=True)
    require(set(claim) == set(binding) | {"claim_commit", "claim_nonce", "state_sha256"}
            and all(claim[k] == v for k,v in binding.items()), "controller_claim_binding")
    after = store.read()
    receipt = authorization.verify_claim_readback(before=before, after=after,
        binding=binding, nonce=claim["claim_nonce"], experiment=MOCK_EXPERIMENT, identity=IDENTITY)
    require(receipt["claim_commit"] == claim["claim_commit"]
            and receipt["state_sha256"] == claim["state_sha256"],
            "controller_claim_readback")
    head = receipt["claim_commit"]
    result = _simulate_claimed(plan, prepared,
                               {**binding,"claim_commit":head},
                               ledger_path, mock_transport)
    return result


def simulate_full_batch(*, store, plan, prepared, reservation_commit,
                        activation_sha, event, ledger_path,
                        fault=None):
    """Consume claim, run hardcoded transport fixture, atomically finalize."""
    require(type(store) is GitJournal and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir() and not store.read_only,"local_mock_only")
    require(fault in (None,"unavailable","invalid_response","overrun"),"mock_fault")
    prepared=tuple(prepared)
    require(all(p==EXPERIMENT.prepare_synthetic(p.validator.id) for p in prepared),
            "transport_synthetic_only")
    fixture = BatchCurlFixture(prepared, fault=fault)
    result=run_local_mock(store=store,plan=plan,prepared=prepared,
        reservation_commit=reservation_commit,activation_sha=activation_sha,
        event=event,ledger_path=ledger_path,
        mock_transport=lambda p:post_synthetic(p,"fixture-only-not-a-real-key",run=fixture))
    receipt=finalize_local_mock(store, result,expected_head=result["binding"]["claim_commit"])
    readback=store.read_result(receipt["bundle_sha256"])
    require(readback["records"]==result["records"],"mock_result_readback")
    return {"mode":"mock","fixture_calls":[p.validator.id for p in fixture.requests],"inference_calls":0,
        "receipt":receipt,"records":readback["records"],"canonical_changes":0}


def rehearse_transport(plan,prepared,binding,ledger_path,*,fault=None,
                       experiment=EXPERIMENT, deployment=None):
    """Hardcoded fake curl subprocess, no external callbacks or network."""
    require(fault in (None,"unavailable","unknown","invalid_response","overrun","short_wait"),
            "academic_fixture_fault")
    prepared=tuple(prepared)
    execution.verify_plan(plan,prepared,experiment=experiment)
    validators=experiment.validators()
    fixture = BatchCurlFixture(prepared, fault=fault, rehearsal=True)
    # Rehearsals use the frozen manifest; reviewed rehearsals
    # additionally exercise the independently pinned admission context.
    if deployment is not None:
        preflight(plan,prepared,experiment=experiment,transport_run=fixture,
                  deployment=deployment)
    result=execution._execute_batch(plan,prepared,binding,ledger_path,experiment=experiment,
        post=lambda p:_bounded_post(p,"fixture-only-not-a-real-key",run=fixture,approved_validator=validators[p.validator.id], transport=RUNTIME.transport, policy=experiment.profile.policy),
        clock=fixture.clock, sleep=fixture.sleep, transport=RUNTIME.transport)
    return result,{"fixture_calls":len(fixture.requests),"waits":fixture.waits,"simulated_elapsed_seconds":fixture.elapsed,
                   "provider_calls":0,"execution_authorized":False}


def reserve_frozen_local(store, plan, prepared, *, expected_head, experiment=EXPERIMENT):
    """Recompute the exact candidate plan before writing to a fixture only."""
    require(type(store) is GitJournal and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir() and not store.read_only,
            "academic_reservation_local_only")
    prepared = tuple(prepared)
    expected = planning.experiment_plan(prepared, activation_id=plan["activation_id"],
        approval_ref=plan["approval_ref"], revision=plan["revision"],
        expires_at=plan["expires_at"], rights_ref=plan["rights_ref"], experiment=experiment)
    require(encode(expected) == encode(plan), "academic_plan_binding")
    return reserve_local(store, expected, prepared, expected_head=expected_head,
                         publication_approved=True, experiment=experiment)

def claim_frozen_local(store, *, plan, prepared, config, env, raw_event,
                       head, parents, message, changes, experiment=EXPERIMENT,
                       identity=IDENTITY, deployment=DEPLOYMENT):
    """Exercise the exact claim CAS on a local fixture only."""
    require(type(store) is GitJournal and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir() and not store.read_only,
            "academic_claim_local_only")
    try:
        record = json.loads(config)
    except (ValueError, UnicodeError):
        raise ValidationError("academic_activation_config") from None
    require(isinstance(record, dict) and set(record) == {"approval", "plan", "reservation_commit"},
            "academic_activation_config")
    before=store.read_reservation(record["reservation_commit"], activation_sha=head)
    binding=authorization.verify_activation(plan=plan, prepared=prepared, snapshot=before,
        config=config, env=env, raw_event=raw_event, head=head, parents=parents,
        message=message, changes=changes, experiment=experiment, identity=identity,
        deployment=deployment, approval=record["approval"])
    nonce=secrets.token_hex(32)
    def transition(current, previous):
        require(current==head and previous==before[1],"store_stale_head")
        candidate=planning.claim_batch(previous,binding=binding,nonce=nonce,experiment=experiment)
        return candidate,None,None
    _,sha,state_hash=store._publish_transition(expected_head=head,
        publication_approved=True,build=transition,message="Consume local academic rehearsal claim")
    result=authorization.verify_claim_readback(before=before,after=store.read(),binding=binding,nonce=nonce,
                                 experiment=experiment,identity=identity)
    require(result["claim_commit"]==sha and result["state_sha256"]==state_hash,
            "academic_claim_readback")
    return result

def validate_rehearsal(bundle,plan,prepared,batch,claim_commit,*,experiment=EXPERIMENT):
    execution.verify_plan(plan,prepared,experiment=experiment)
    require(batch["plan_sha256"]==digest(encode(plan)) and batch["attempts"]==plan["attempts"],
            "academic_result_plan")
    return publication.validate_rehearsal_bundle(bundle,batch,claim_commit,experiment=experiment)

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


def rehearsal_store(store, *, experiment):
    require(type(store) is GitJournal and isinstance(store.configuration.remote, Path)
            and store.configuration.remote.is_dir() and not store.read_only,
            "academic_publication_local_only")
    return GitJournal(configuration=store.configuration, checks=replace(
        store.checks, result=partial(publication.validate_rehearsal_bundle, experiment=experiment)))


def finalize_rehearsal(store, result, plan, prepared, *, expected_head, experiment):
    """Only rehearsal-mode receipts; never attach observed live provenance."""
    require(Path(store.remote).is_absolute() and Path(store.remote).is_dir()
            and not store.read_only,"academic_publication_local_only")
    require(isinstance(expected_head,str) and HEX.fullmatch(expected_head),
            "store_expected_head")
    def transition(head, previous):
        require(bool(previous["batches"]),"result_claim")
        batch=previous["batches"][-1]
        require("claim" in batch and "result" not in batch,"result_already_finalized")
        bundle=json.loads(encode(result_envelope(result)))
        totals=validate_rehearsal(bundle,plan,prepared,batch,head,experiment=experiment)
        require(store._validate_result(bundle,batch,head)==totals,"academic_result_metadata")
        now=datetime.now(timezone.utc)
        require(now>=utc(batch["claim"]["claimed_at"])
            and all(row["finished_at"] is None or utc(row["finished_at"])<=now
                    for row in bundle["ledger"]),"result_time")
        pointer={"claim_commit":head,"bundle_sha256":digest(encode(bundle)),
                 "recorded_at":now.isoformat(),"totals":totals}
        candidate=json.loads(encode(previous))
        candidate["batches"][-1]["result"]=pointer
        return candidate,bundle,pointer
    pointer,sha,state_hash=store._publish_transition(expected_head=expected_head,
        publication_approved=True,build=transition,message="Finalize OFFLINE academic fixture only")
    return {"result_commit":sha,"state_sha256":state_hash,**pointer}


def verify_atomic_publication(store,plan,prepared,claim,root,*,experiment=EXPERIMENT,deployment=None):
    require(type(store) is GitJournal and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir(),"academic_publication_local_only")
    root=Path(root)
    head,state=store.read()
    binding={k:claim[k] for k in BINDING}
    require(head==binding["claim_commit"] and claim["execution_authorized"] is False,
            "academic_fixture_claim")
    count=experiment.profile.policy.max_requests
    result,stats=rehearse_transport(plan,prepared,binding,root/"atomic.sqlite3",
        experiment=experiment,deployment=deployment)
    fixture=rehearsal_store(store, experiment=experiment)
    altered=deepcopy(result)
    altered["records"][0]["identity"]["request_sha256"]="0"*64
    try:
        finalize_rehearsal(fixture, altered,plan,prepared,expected_head=head,experiment=experiment)
    except ValidationError:
        require(fixture.read()==(head,state),"academic_invalid_result_mutation")
    else:
        raise ValidationError("academic_invalid_result_accepted")
    receipt=finalize_rehearsal(fixture, result,plan,prepared,expected_head=head,experiment=experiment)
    reopened=rehearsal_store(store, experiment=experiment)
    new,after=reopened.read()
    require(new==receipt["result_commit"] and digest(encode(after))==receipt["state_sha256"],
            "academic_atomic_readback")
    persisted=reopened.read_result(receipt["bundle_sha256"])
    require(persisted==result_envelope(result)
            and receipt["totals"]["provisional"]==stats["fixture_calls"]==count,
            "academic_atomic_readback")
    try:
        finalize_rehearsal(reopened, result,plan,prepared,expected_head=head,experiment=experiment)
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
        require(str(exc)=="result_schema","academic_fixture_isolation")
    else:
        raise ValidationError("academic_fixture_isolation")
    return {"mode":"isolated_atomic_academic_publication","attempts":count,
        "fixture_calls":count,"atomic_pointer_and_bundle":True,"fresh_reader_verified":True,
        "tampered_result_rejected":True,"publication_replay_rejected":True,
        "ordinary_store_rejected_fixture":True,"provider_calls":0,
        "production_journal_writes":0,"canonical_changes":0,"execution_authorized":False}


def verify_profile_rehearsal(experiment, prepared, *, deployment):
    """Exercise the current profile on one disposable experiment ref."""
    prepared = tuple(prepared)
    profile = experiment.profile
    identity = replace(IDENTITY, repository="fixture/rehearsal",
        ref="refs/heads/experiment/isolated-rehearsal",
        actor="fixture", workflow_path=".github/workflows/offline.yml",
        workflow_id=1, workflow_name="Offline rehearsal", job_key="fixture",
        job_name="Offline fixture", activation_path="pipeline/.auditor-activation.json")
    owner = "data/studies/offline/experiments/isolated-rehearsal"
    checks = journal_checks(experiment, identity)
    with tempfile.TemporaryDirectory(prefix="ygg-academic-") as directory:
        root = Path(directory)
        remote = root / "experiment.git"
        remote.mkdir()
        # This companion and approval are fabricated only within this disposable local fixture.
        from dataclasses import asdict
        infrastructure = encode({"schema": "experiment-infrastructure", "version": 3,
            "profile_blob": profile.profile_blob, "workflow": asdict(identity),
            "journal": {"experiment_directory": owner, "git_timeout_seconds": 45},
            "runtime": asdict(RUNTIME)})
        infrastructure_path = root / "infrastructure.json"
        infrastructure_path.write_bytes(infrastructure)
        deployment = replace(deployment, infrastructure_path=infrastructure_path,
            infrastructure_sha256=digest(infrastructure), profile_blob=profile.profile_blob,
            credential_ref=profile.validators[0].provider.credential_ref)
        config = JournalConfiguration(remote, identity.ref, "a"*64, 45,
            profile_blob=profile.profile_blob, experiment_directory=owner,
            activation_path=identity.activation_path,
            infrastructure_sha256=deployment.infrastructure_sha256)
        seed = GitJournal(checks=checks, configuration=config)
        def git(*args, **kwargs):
            return seed._run_git(remote, *args, **kwargs).decode().strip()
        git("init", "--bare", "--object-format=sha256")
        empty = git("mktree", input_bytes=b"")
        tree = seed._replace_tree_files(remote, empty, {
            owner + "/profile.json": profile.manifest_bytes,
            owner + "/infrastructure.json": infrastructure,
            owner + "/reservations.json": encode(initial_state()),
            owner + "/protocol.json": profile.protocol_bytes,
            owner + "/tasks.json": profile.tasks_bytes,
            owner + "/rights.json": profile.source_rights_bytes,
            identity.workflow_path: b"name: Offline rehearsal",
        })
        revision = git("commit-tree", tree, "-m", "Freeze local rehearsal")
        git("update-ref", identity.ref, revision)
        store = GitJournal(checks=checks, configuration=replace(config, genesis=revision))
        now = datetime.now(timezone.utc)
        window = min(profile.policy.max_approval_seconds, profile.policy.max_batch_seconds + 300)
        approval = dict(approval_record(profile, owner=identity.actor),
            revision=revision, approved_at=now.isoformat(),
            expires_at=(now+timedelta(seconds=window)).isoformat())
        plan = authorization.plan_from_approval(approval, identity=identity, experiment=experiment)
        reservation = reserve_frozen_local(store, plan, prepared, expected_head=revision,
                                            experiment=experiment)["reservation_commit"]
        config_bytes = authorization.live_activation(approval, reservation,
                                                      identity=identity, experiment=experiment)
        activation = store.activate(config_bytes, expected_head=reservation,
                                    publication_approved=True)["activation_sha"]
        before = store.read()
        replay = dict(plan, activation_id="academic-local-duplicate")
        try:
            reserve_frozen_local(store, replay, prepared, expected_head=activation,
                                 experiment=experiment)
        except ValidationError as exc:
            require(str(exc)=="cross_activation_duplicate", "academic_replay_failure")
        else:
            raise ValidationError("academic_replay_not_rejected")
        require(store.read()==before, "academic_replay_mutated_state")
        message = git("show", "-s", "--format=%B", activation)
        parents = git("rev-list", "--parents", "-n", "1", activation).split()[1:]
        changes = git("diff-tree", "--no-commit-id", "--name-status", "-r",
                      reservation, activation).splitlines()
        env = dict(GITHUB_ACTIONS="true", RUNNER_ENVIRONMENT="github-hosted",
            GITHUB_REPOSITORY=identity.repository, GITHUB_REF=identity.ref, GITHUB_EVENT_NAME="push",
            GITHUB_ACTOR=identity.actor, GITHUB_TRIGGERING_ACTOR=identity.actor, GITHUB_RUN_ATTEMPT="1",
            GITHUB_WORKFLOW_REF=identity.workflow, GITHUB_WORKFLOW_SHA=activation,
            GITHUB_SHA=activation, GITHUB_RUN_ID="123", GITHUB_JOB=identity.job_key)
        event = dict(ref=identity.ref, repository={"full_name":identity.repository},
            sender={"login":identity.actor}, created=False, deleted=False, forced=False,
            before=reservation, after=activation, head_commit={"id":activation,"message":message})
        args = dict(plan=plan, prepared=prepared, config=config_bytes, env=env, raw_event=event,
            head=activation, parents=parents, message=message, changes=changes,
            experiment=experiment, identity=identity, deployment=deployment)
        rejected = 0
        for mutation in (dict(env=dict(env,GITHUB_RUN_ATTEMPT="2")),
                         dict(env=dict(env,GITHUB_JOB="verify")),
                         dict(env=dict(env,GITHUB_WORKFLOW_REF="other")),
                         dict(changes=changes+["M\tpipeline/src/auditor/transport.py"]),
                         dict(config=config_bytes+b" ")):
            try:
                claim_frozen_local(store, **{**args, **mutation})
            except ValidationError:
                rejected += 1
            else:
                raise ValidationError("academic_invalid_activation_accepted")
            require(store.read()==before, "academic_rejection_mutated_state")
        receipt = claim_frozen_local(store, **args)
        reopened = GitJournal(checks=checks, configuration=store.configuration)
        after = reopened.read()
        require(receipt["claim_commit"]==after[0] and receipt["execution_authorized"] is False,
                "academic_claim_readback")
        try:
            claim_frozen_local(reopened, **args)
        except ValidationError:
            require(reopened.read()==after, "academic_replay_mutated_state")
        else:
            raise ValidationError("academic_claim_replay")
        transport = verify_transport_rehearsal(plan, prepared, after, receipt, root,
            experiment=experiment, deployment=deployment)
        require(reopened.read()==after, "academic_fixture_journal_mutation")
        report = verify_atomic_publication(store, plan, prepared, receipt, root,
            experiment=experiment, deployment=deployment)
        report.update(transport_rehearsal=transport, invalid_activations_rejected=rejected,
                      claim_replay_rejected=True, cross_activation_replay_rejected=True)
        return report
