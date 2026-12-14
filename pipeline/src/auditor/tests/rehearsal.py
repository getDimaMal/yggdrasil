"""Isolated integration and reconstruction scenarios; never live authority."""

import json
import os
import secrets
import tempfile
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path

from auditor.auditor_composition import compose_authorization, compose_planning
from auditor.auditor_utils import HEX, ValidationError, digest, encode, require, utc
from auditor.execution import execution_service as execution
from auditor.execution import publication_service as publication
from auditor.execution.runner_service import preflight
from auditor.execution.transport_adapter import _bounded_post
from auditor.experiment import require_reviewed_profile
from auditor.journal import JournalStorage
from auditor.models.receipts import BINDING, result_envelope
from auditor.tests.fixtures import (
    DEPLOYMENT,
    EXPERIMENT,
    IDENTITY,
    RUNTIME,
    BatchCurlFixture,
    approval_record,
    init_experiment_journal,
)


def rehearse_transport(
    plan, prepared, binding, ledger_path, *, fault=None, experiment=EXPERIMENT, deployment=None
):
    """Hardcoded fake curl subprocess, no external callbacks or network."""
    require(
        fault in (None, "unavailable", "unknown", "invalid_response", "overrun", "short_wait"),
        "academic_fixture_fault",
    )
    prepared = tuple(prepared)
    execution.verify_plan(
        plan, prepared, experiment=experiment, planning=compose_planning(experiment)
    )
    validators = experiment.validators()
    fixture = BatchCurlFixture(prepared, fault=fault, rehearsal=True)
    # Rehearsals use the frozen manifest; reviewed rehearsals
    # additionally exercise the independently pinned admission context.
    if deployment is not None:
        preflight(
            plan,
            prepared,
            experiment=experiment,
            planning=compose_planning(experiment),
            transport_run=fixture,
            deployment=deployment,
            review_profile=require_reviewed_profile,
        )
    result = execution._execute_batch(
        plan,
        prepared,
        binding,
        ledger_path,
        experiment=experiment,
        planning=compose_planning(experiment),
        post=lambda p: _bounded_post(
            p,
            "fixture-only-not-a-real-key",
            run=fixture,
            approved_validator=validators[p.validator.id],
            transport=RUNTIME.transport,
            policy=experiment.profile.policy,
        ),
        clock=fixture.clock,
        sleep=fixture.sleep,
        transport=RUNTIME.transport,
    )
    return result, {
        "fixture_calls": len(fixture.requests),
        "waits": fixture.waits,
        "simulated_elapsed_seconds": fixture.elapsed,
        "provider_calls": 0,
        "execution_authorized": False,
    }


def reserve_frozen_local(store, plan, prepared, *, expected_head, experiment=EXPERIMENT):
    """Recompute the exact candidate plan before writing to a fixture only."""
    require(
        type(store) is JournalStorage
        and Path(store.remote).is_absolute()
        and Path(store.remote).is_dir()
        and not store.read_only,
        "academic_reservation_local_only",
    )
    prepared = tuple(prepared)
    expected = compose_planning(experiment).build_experiment_plan(
        prepared,
        activation_id=plan["activation_id"],
        approval_ref=plan["approval_ref"],
        revision=plan["revision"],
        expires_at=plan["expires_at"],
        rights_ref=plan["rights_ref"],
    )
    require(encode(expected) == encode(plan), "academic_plan_binding")

    def build(head, previous):
        candidate = compose_planning(experiment).reserve_batch(previous, expected, prepared)
        return candidate, None, None

    _, sha, state_hash = store._publish_transition(
        expected_head=expected_head,
        publication_approved=True,
        build=build,
        message="Reserve reviewed local fixture",
    )
    return {"reservation_commit": sha, "state_sha256": state_hash}


def claim_frozen_local(
    store,
    *,
    plan,
    prepared,
    config,
    env,
    raw_event,
    head,
    parents,
    message,
    changes,
    experiment=EXPERIMENT,
    identity=IDENTITY,
    deployment=DEPLOYMENT,
):
    """Exercise the exact claim CAS on a local fixture only."""
    require(
        type(store) is JournalStorage
        and Path(store.remote).is_absolute()
        and Path(store.remote).is_dir()
        and not store.read_only,
        "academic_claim_local_only",
    )
    try:
        record = json.loads(config)
    except (ValueError, UnicodeError):
        raise ValidationError("academic_activation_config") from None
    require(
        isinstance(record, dict) and set(record) == {"approval", "plan", "reservation_commit"},
        "academic_activation_config",
    )
    before = store.read_reservation(record["reservation_commit"], activation_sha=head)
    execution.verify_plan(
        plan, prepared, experiment=experiment, planning=compose_planning(experiment)
    )
    binding = compose_authorization(experiment).verify_activation(
        plan=plan,
        snapshot=before,
        config=config,
        env=env,
        raw_event=raw_event,
        head=head,
        parents=parents,
        message=message,
        changes=changes,
        identity=identity,
        deployment=deployment,
        approval=record["approval"],
    )
    nonce = secrets.token_hex(32)

    def transition(current, previous):
        require(current == head and previous == before[1], "store_stale_head")
        candidate = compose_planning(experiment).claim_batch(previous, binding=binding, nonce=nonce)
        return candidate, None, None

    _, sha, state_hash = store._publish_transition(
        expected_head=head,
        publication_approved=True,
        build=transition,
        message="Consume local academic rehearsal claim",
    )
    result = compose_authorization(experiment).verify_claim_readback(
        before=before, after=store.read(), binding=binding, nonce=nonce, identity=identity
    )
    require(
        result["claim_commit"] == sha and result["state_sha256"] == state_hash,
        "academic_claim_readback",
    )
    return result


def validate_rehearsal(bundle, plan, prepared, batch, claim_commit, *, experiment=EXPERIMENT):
    execution.verify_plan(
        plan, prepared, experiment=experiment, planning=compose_planning(experiment)
    )
    require(
        batch["plan_sha256"] == digest(encode(plan)) and batch["attempts"] == plan["attempts"],
        "academic_result_plan",
    )
    return publication.validate_rehearsal_bundle(bundle, batch, claim_commit, experiment=experiment)


def save_rehearsal(result, plan, prepared, batch, claim_commit, root, *, experiment=EXPERIMENT):
    bundle = json.loads(encode(result_envelope(result)))
    totals = validate_rehearsal(bundle, plan, prepared, batch, claim_commit, experiment=experiment)
    raw = encode(bundle)
    key = digest(raw)
    path = Path(root) / ("offline-result-" + key + ".json")
    # Exclusive fixture file, no overwrite, no publication to GitHub.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    readback = path.read_bytes()
    require(
        digest(readback) == key
        and readback == raw
        and validate_rehearsal(
            json.loads(readback), plan, prepared, batch, claim_commit, experiment=experiment
        )
        == totals,
        "academic_result_readback",
    )
    return bundle, totals


def verify_transport_rehearsal(
    plan, prepared, snapshot, claim, root, *, experiment=EXPERIMENT, deployment=None
):
    head, state = snapshot
    batch = state["batches"][-1]
    binding = {k: claim[k] for k in BINDING}
    require(
        head == binding["claim_commit"] and claim["execution_authorized"] is False,
        "academic_fixture_claim",
    )
    count = experiment.profile.policy.max_requests
    spacing = experiment.profile.policy.spacing_seconds
    scenarios = {}
    for fault in (None, "unavailable", "unknown", "invalid_response", "overrun", "short_wait"):
        name = fault or "success"
        result, stats = rehearse_transport(
            plan,
            prepared,
            binding,
            Path(root) / (name + ".sqlite3"),
            fault=fault,
            experiment=experiment,
            deployment=deployment,
        )
        bundle, totals = save_rehearsal(
            result, plan, prepared, batch, head, root, experiment=experiment
        )
        expected = count if fault is None else 1
        require(
            stats["fixture_calls"] == expected
            and totals["attempted"] == expected
            and totals["not_run"] == count - expected,
            "academic_fixture_stop",
        )
        require(
            stats["waits"]
            == (
                [spacing] * (count - 1)
                if fault is None
                else [spacing]
                if fault == "short_wait"
                else []
            ),
            "academic_fixture_pacing",
        )
        require(
            totals["provisional"]
            == (count if fault is None else int(fault in ("overrun", "short_wait")))
            and totals["usage_unknown"]
            == int(fault in ("unavailable", "unknown", "invalid_response"))
            and totals["overruns"] == int(fault == "overrun"),
            "academic_fixture_accounting",
        )
        scenarios[name] = {**stats, **totals, "receipt_readback": True}
        if fault is None:
            rejected = 0
            for mutation in ("order", "usage", "evidence", "mode", "binding"):
                altered = deepcopy(bundle)
                if mutation == "order":
                    altered["records"].reverse()
                elif mutation == "usage":
                    altered["records"][0]["usage"]["total_tokens"] += 1
                elif mutation == "evidence":
                    altered["records"][0]["decision"]["evidence_ids"] = ["unbound"]
                elif mutation == "mode":
                    altered["mode"] = "live"
                else:
                    altered["binding"]["run_id"] = "999"
                try:
                    validate_rehearsal(altered, plan, prepared, batch, head, experiment=experiment)
                except ValidationError:
                    rejected += 1
                else:
                    raise ValidationError("academic_mutated_receipt_accepted")
            require(rejected == 5, "academic_receipt_mutation")
    return {
        "mode": "academic_offline_transport_rehearsal",
        "scenarios": scenarios,
        "receipt_mutations_rejected": rejected,
        "production_journal_writes": 0,
        "provider_calls": 0,
        "canonical_changes": 0,
        "execution_authorized": False,
    }


def rehearsal_store(store, *, experiment):
    require(
        type(store) is JournalStorage
        and isinstance(store.configuration.remote, Path)
        and store.configuration.remote.is_dir()
        and not store.read_only,
        "academic_publication_local_only",
    )
    return JournalStorage(
        configuration=store.configuration,
        checks=replace(
            store.checks,
            result=partial(publication.validate_rehearsal_bundle, experiment=experiment),
        ),
    )


def finalize_rehearsal(store, result, plan, prepared, *, expected_head, experiment):
    """Only rehearsal-mode receipts; never attach observed live provenance."""
    require(
        Path(store.remote).is_absolute() and Path(store.remote).is_dir() and not store.read_only,
        "academic_publication_local_only",
    )
    require(isinstance(expected_head, str) and HEX.fullmatch(expected_head), "store_expected_head")

    def transition(head, previous):
        require(bool(previous["batches"]), "result_claim")
        batch = previous["batches"][-1]
        require("claim" in batch and "result" not in batch, "result_already_finalized")
        bundle = json.loads(encode(result_envelope(result)))
        totals = validate_rehearsal(bundle, plan, prepared, batch, head, experiment=experiment)
        require(store.checks.result(bundle, batch, head) == totals, "academic_result_metadata")
        now = datetime.now(timezone.utc)
        require(
            now >= utc(batch["claim"]["claimed_at"])
            and all(
                row["finished_at"] is None or utc(row["finished_at"]) <= now
                for row in bundle["ledger"]
            ),
            "result_time",
        )
        pointer = {
            "claim_commit": head,
            "bundle_sha256": digest(encode(bundle)),
            "recorded_at": now.isoformat(),
            "totals": totals,
        }
        candidate = json.loads(encode(previous))
        candidate["batches"][-1]["result"] = pointer
        return candidate, bundle, pointer

    pointer, sha, state_hash = store._publish_transition(
        expected_head=expected_head,
        publication_approved=True,
        build=transition,
        message="Finalize OFFLINE academic fixture only",
    )
    return {"result_commit": sha, "state_sha256": state_hash, **pointer}


def verify_atomic_publication(
    store, plan, prepared, claim, root, *, experiment=EXPERIMENT, deployment=None
):
    require(
        type(store) is JournalStorage
        and Path(store.remote).is_absolute()
        and Path(store.remote).is_dir(),
        "academic_publication_local_only",
    )
    root = Path(root)
    head, state = store.read()
    binding = {k: claim[k] for k in BINDING}
    require(
        head == binding["claim_commit"] and claim["execution_authorized"] is False,
        "academic_fixture_claim",
    )
    count = experiment.profile.policy.max_requests
    result, stats = rehearse_transport(
        plan,
        prepared,
        binding,
        root / "atomic.sqlite3",
        experiment=experiment,
        deployment=deployment,
    )
    fixture = rehearsal_store(store, experiment=experiment)
    altered = deepcopy(result)
    altered["records"][0]["identity"]["request_sha256"] = "0" * 64
    try:
        finalize_rehearsal(
            fixture, altered, plan, prepared, expected_head=head, experiment=experiment
        )
    except ValidationError:
        require(fixture.read() == (head, state), "academic_invalid_result_mutation")
    else:
        raise ValidationError("academic_invalid_result_accepted")
    receipt = finalize_rehearsal(
        fixture, result, plan, prepared, expected_head=head, experiment=experiment
    )
    reopened = rehearsal_store(store, experiment=experiment)
    new, after = reopened.read()
    require(
        new == receipt["result_commit"] and digest(encode(after)) == receipt["state_sha256"],
        "academic_atomic_readback",
    )
    persisted = reopened.read_result(receipt["bundle_sha256"])
    require(
        persisted == result_envelope(result)
        and receipt["totals"]["provisional"] == stats["fixture_calls"] == count,
        "academic_atomic_readback",
    )
    try:
        finalize_rehearsal(
            reopened, result, plan, prepared, expected_head=head, experiment=experiment
        )
    except ValidationError as exc:
        require(str(exc) == "store_stale_head", "academic_publication_replay")
    else:
        raise ValidationError("academic_publication_replay")
    require(reopened.read() == (new, after), "academic_replay_mutation")
    # Ordinary store must reject this journal rather than treating fake
    # academic decisions as provider evidence, even on the same local remote.
    try:
        store.read()
    except ValidationError as exc:
        require(str(exc) == "result_schema", "academic_fixture_isolation")
    else:
        raise ValidationError("academic_fixture_isolation")
    return {
        "mode": "isolated_atomic_academic_publication",
        "attempts": count,
        "fixture_calls": count,
        "atomic_pointer_and_bundle": True,
        "fresh_reader_verified": True,
        "tampered_result_rejected": True,
        "publication_replay_rejected": True,
        "ordinary_store_rejected_fixture": True,
        "provider_calls": 0,
        "production_journal_writes": 0,
        "canonical_changes": 0,
        "execution_authorized": False,
    }


def verify_profile_rehearsal(experiment, prepared, *, deployment):
    """Exercise the current profile on one disposable experiment ref."""
    prepared = tuple(prepared)
    profile = experiment.profile
    identity = replace(
        IDENTITY,
        repository="fixture/rehearsal",
        ref="refs/heads/experiment/" + profile.experiment_id,
        actor="fixture",
        workflow_path=".github/workflows/offline.yml",
        workflow_id=1,
        workflow_name="Offline rehearsal",
        job_key="fixture",
        job_name="Offline fixture",
        activation_path="pipeline/.auditor-activation.json",
    )
    owner = "data/studies/offline/experiments/" + profile.experiment_id
    with tempfile.TemporaryDirectory(prefix="ygg-academic-") as directory:
        root = Path(directory)
        remote = root / "experiment.git"
        remote.mkdir()
        # This companion and approval are fabricated only within this disposable local fixture.
        from dataclasses import asdict

        infrastructure = encode(
            {
                "schema": "experiment-infrastructure",
                "version": 3,
                "profile_blob": profile.profile_blob,
                "workflow": asdict(identity),
                "journal": {"experiment_directory": owner, "git_timeout_seconds": 45},
                "runtime": asdict(RUNTIME),
            }
        )
        infrastructure_path = root / "infrastructure.json"
        infrastructure_path.write_bytes(infrastructure)
        deployment = replace(
            deployment,
            infrastructure_path=infrastructure_path,
            infrastructure_sha256=digest(infrastructure),
            profile_blob=profile.profile_blob,
            credential_ref=profile.validators[0].provider.credential_ref,
        )
        store = init_experiment_journal(
            remote,
            experiment=experiment,
            identity=identity,
            infrastructure=infrastructure,
            experiment_directory=owner,
            files={
                owner + "/protocol.json": profile.protocol_bytes,
                owner + "/tasks.json": profile.tasks_bytes,
                owner + "/rights.json": profile.source_rights_bytes,
                identity.workflow_path: b"name: Offline rehearsal",
            },
        )
        revision = store.genesis

        def git(*args, **kwargs):
            return store._run_git(remote, *args, **kwargs).decode().strip()

        now = datetime.now(timezone.utc)
        window = min(profile.policy.max_approval_seconds, profile.policy.max_batch_seconds + 300)
        approval = dict(
            approval_record(profile, owner=identity.actor),
            revision=revision,
            approved_at=now.isoformat(),
            expires_at=(now + timedelta(seconds=window)).isoformat(),
        )
        plan = compose_authorization(experiment).plan_from_approval(approval, identity=identity)
        reservation = reserve_frozen_local(
            store, plan, prepared, expected_head=revision, experiment=experiment
        )["reservation_commit"]
        config_bytes = compose_authorization(experiment).live_activation(
            approval, reservation, identity=identity
        )
        activation = store.activate(
            config_bytes, expected_head=reservation, publication_approved=True
        )["activation_sha"]
        before = store.read()
        replay = dict(plan, activation_id="academic-local-duplicate")
        try:
            reserve_frozen_local(
                store, replay, prepared, expected_head=activation, experiment=experiment
            )
        except ValidationError as exc:
            require(str(exc) == "cross_activation_duplicate", "academic_replay_failure")
        else:
            raise ValidationError("academic_replay_not_rejected")
        require(store.read() == before, "academic_replay_mutated_state")
        message = git("show", "-s", "--format=%B", activation)
        parents = git("rev-list", "--parents", "-n", "1", activation).split()[1:]
        changes = git(
            "diff-tree", "--no-commit-id", "--name-status", "-r", reservation, activation
        ).splitlines()
        env = dict(
            GITHUB_ACTIONS="true",
            RUNNER_ENVIRONMENT="github-hosted",
            GITHUB_REPOSITORY=identity.repository,
            GITHUB_REF=identity.ref,
            GITHUB_EVENT_NAME="push",
            GITHUB_ACTOR=identity.actor,
            GITHUB_TRIGGERING_ACTOR=identity.actor,
            GITHUB_RUN_ATTEMPT="1",
            GITHUB_WORKFLOW_REF=identity.workflow,
            GITHUB_WORKFLOW_SHA=activation,
            GITHUB_SHA=activation,
            GITHUB_RUN_ID="123",
            GITHUB_JOB=identity.job_key,
        )
        event = dict(
            ref=identity.ref,
            repository={"full_name": identity.repository},
            sender={"login": identity.actor},
            created=False,
            deleted=False,
            forced=False,
            before=reservation,
            after=activation,
            head_commit={"id": activation, "message": message},
        )
        args = dict(
            plan=plan,
            prepared=prepared,
            config=config_bytes,
            env=env,
            raw_event=event,
            head=activation,
            parents=parents,
            message=message,
            changes=changes,
            experiment=experiment,
            identity=identity,
            deployment=deployment,
        )
        rejected = 0
        for mutation in (
            dict(env=dict(env, GITHUB_RUN_ATTEMPT="2")),
            dict(env=dict(env, GITHUB_JOB="verify")),
            dict(env=dict(env, GITHUB_WORKFLOW_REF="other")),
            dict(changes=changes + ["M\tpipeline/src/auditor/transport.py"]),
            dict(config=config_bytes + b" "),
        ):
            try:
                claim_frozen_local(store, **{**args, **mutation})
            except ValidationError:
                rejected += 1
            else:
                raise ValidationError("academic_invalid_activation_accepted")
            require(store.read() == before, "academic_rejection_mutated_state")
        receipt = claim_frozen_local(store, **args)
        reopened = JournalStorage(checks=store.checks, configuration=store.configuration)
        after = reopened.read()
        require(
            receipt["claim_commit"] == after[0] and receipt["execution_authorized"] is False,
            "academic_claim_readback",
        )
        try:
            claim_frozen_local(reopened, **args)
        except ValidationError:
            require(reopened.read() == after, "academic_replay_mutated_state")
        else:
            raise ValidationError("academic_claim_replay")
        transport = verify_transport_rehearsal(
            plan, prepared, after, receipt, root, experiment=experiment, deployment=deployment
        )
        require(reopened.read() == after, "academic_fixture_journal_mutation")
        report = verify_atomic_publication(
            store, plan, prepared, receipt, root, experiment=experiment, deployment=deployment
        )
        report.update(
            transport_rehearsal=transport,
            invalid_activations_rejected=rejected,
            claim_replay_rejected=True,
            cross_activation_replay_rejected=True,
        )
        return report
