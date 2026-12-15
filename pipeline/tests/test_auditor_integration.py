import json
import os
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from features.auditor.auditor_service import build_observed_result_candidate
from features.auditor.auditor_utils import ValidationError, digest, encode, utc
from features.auditor.execution.attempt_ledger_storage import AttemptLedgerStorage
from features.auditor.experiment import ExperimentManifestService, build_activation_message
from features.auditor.journal import JournalStorage, validate_batch_plan_schema
from features.auditor.models.infrastructure_model import ExecutionContext, ExecutionTrust
from features.auditor.protocols import academic_alignment
from features.auditor.tests.fixtures import (
    EXPERIMENT,
    GENESIS,
    IDENTITY,
    MOCK_EXPERIMENT,
    CurlFixture,
    approval_record,
    envelope,
    init_experiment_journal,
    post_synthetic,
    reviewed_journal,
    workflow_records,
)
from features.auditor.tests.profile_fixture import ProfileFixture
from pipeline_composition import (
    compose_auditor,
    compose_authorization,
    compose_github,
    compose_journal,
    compose_planning,
    compose_publication,
    compose_runner,
    verify_finalized_experiment,
)
from runner_controller import compose_workflow, workflow_preflight

from pipeline.tests.rehearsal import rehearsal_store, reserve_frozen_local


class TestMockTransport(unittest.TestCase):
    def setUp(self):
        self.ps = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]
        self.key = "fixture-not-a-real-key"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_rejects_changed_payload_endpoint_and_scope(self):
        p = self.ps[0]
        f = CurlFixture(p)
        for changed in (
            replace(p, body=p.body + b" "),
            replace(p, scope="fixture_alignment"),
            replace(
                p,
                validator=replace(
                    p.validator,
                    provider=replace(p.validator.provider, endpoint="https://invalid.example"),
                ),
            ),
        ):
            with self.assertRaisesRegex(ValidationError, "transport_synthetic_only"):
                post_synthetic(changed, self.key, run=f)
        self.assertEqual(f.calls, [])


class TestPlanLedgerIntegration(unittest.TestCase):
    def setUp(self):
        self.ps = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]
        self.key = "fixture-not-a-real-key"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def plan(self, ps, caps=None, *, tokens=10000):
        totals = {}
        for p in ps:
            c = totals.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            c["requests"] += 1
            c["tokens"] += tokens
        return compose_planning(EXPERIMENT).build_plan(
            activation_id="transport-fixture",
            approval_ref="fixture",
            rights_ref="fixture",
            revision="a" * 64,
            expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            prepared=ps,
            reservations={p.identity["request_sha256"]: tokens for p in ps},
            provider_budgets=totals if caps is None else caps,
        )

    def test_enforces_shared_budget_and_durable_replay(self):
        # Plan aggregation and durable replay protection use the real
        # production planner/ledger, not a second in-memory rate limiter.
        a, b = self.ps[1:]
        provider = a.validator.provider.id
        self.assertEqual(provider, b.validator.provider.id)
        with self.assertRaisesRegex(ValidationError, "provider_budget"):
            self.plan([a, b], {provider: {"requests": 1, "tokens": 10000}})
        plan = self.plan([a, b])
        ledger = AttemptLedgerStorage(
            Path(self.tmp.name) / "replay.sqlite3",
            plan,
            validate_plan=validate_batch_plan_schema,
            initialize=True,
        )
        ledger.reserve(a)
        with self.assertRaisesRegex(ValidationError, "attempt_already_reserved"):
            ledger.reserve(a)
        ledger.reserve(b)
        self.assertEqual(sum(r["status"] == "reserved" for r in ledger.snapshot()), 2)


class TestLocalRehearsalIsolation(unittest.TestCase):
    def test_reserve_rejects_remote_before_io(self):
        store = reviewed_journal()
        with patch.object(store, "publish_transition", side_effect=AssertionError("remote write")):
            with self.assertRaisesRegex(ValidationError, "academic_reservation_local_only"):
                reserve_frozen_local(store, {}, [], expected_head=GENESIS)

    def test_claim_rejects_remote_before_io(self):
        from pipeline.tests.rehearsal import claim_frozen_local

        store = reviewed_journal()
        with patch.object(store, "_load", side_effect=AssertionError("remote read")):
            with self.assertRaisesRegex(ValidationError, "academic_claim_local_only"):
                claim_frozen_local(
                    store,
                    plan={},
                    prepared=[],
                    config=b"",
                    env={},
                    raw_event={},
                    head="a" * 64,
                    parents=[],
                    message="",
                    changes=[],
                )

    def test_publication_rejects_remote(self):
        with self.assertRaisesRegex(ValidationError, "academic_publication_local_only"):
            rehearsal_store(reviewed_journal(), experiment=EXPERIMENT)


class TestValidatorCohortIntegration(unittest.TestCase):
    def test_supports_multiple_models_in_shared_provider_cohort(self):
        ps = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]
        self.assertEqual(
            [p.validator.model.name for p in ps],
            ["fixture/validator-a", "fixture/validator-b", "fixture/validator-c"],
        )
        self.assertEqual(len({p.identity["request_sha256"] for p in ps}), 3)
        self.assertEqual(len({p.payload_sha256 for p in ps}), 1)
        self.assertEqual(ps[0].validator, EXPERIMENT.get_validators()["validator-a"])
        for p in ps:
            b = json.loads(p.body)
            self.assertEqual(b["response_format"], EXPERIMENT.get_protocol()[0]["response_format"])
            self.assertEqual(b["messages"], json.loads(ps[0].body)["messages"])
            self.assertEqual(b["reasoning_effort"], "low")
            self.assertEqual(b["max_completion_tokens"], 500)
            self.assertEqual(p.validator.provider.credential_ref, "FIXTURE_API_KEY")
            compose_planning(MOCK_EXPERIMENT).validate_identity(p.identity)
            self.assertEqual(
                post_synthetic(p, "fixture-only", run=CurlFixture(p)), encode(envelope(p))
            )
        r = EXPERIMENT.compare(ps, [EXPERIMENT.normalize(p, encode(envelope(p))) for p in ps])
        self.assertTrue(r["relation_agreement"])
        self.assertIsNone(r["accepted_relation"])
        with self.assertRaisesRegex(ValidationError, "validator_set"):
            EXPERIMENT.compare([*ps[:2], ps[0]], [])


class TestOwnerRunnerIntegration(unittest.TestCase):
    """
    The actual live-shaped path, confined to a disposable synthetic profile.

    Only the external readers, Git destination and clock are substituted.
    No production validator, owner/runner service or journal transition is
    patched. No fixture output is retained as scientific/provider evidence.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.profile = ProfileFixture(
            self.root,
            task_count=1,
            directory="data/studies/example/experiments/offline-profile-fixture",
        )
        self.experiment = self.profile.experiment
        self.identity = replace(
            IDENTITY,
            workflow_path=".github/workflows/auditor-execution.yml",
            workflow_name="Auditor experiment execution",
            job_key="execute",
            job_name="Authorized auditor experiment",
        )
        self.remote = "https://github.com/" + self.identity.repository + ".git"
        self.ref = self.identity.ref
        self.owner_directory = (
            "data/studies/example/experiments/" + self.experiment.profile.experiment_id
        )
        self.local = self.root / "isolated.git"
        self.local.mkdir()

        self.elapsed = 0.0
        self.epoch = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.calls, self.keys, self.waits, self.lines = [], [], [], []
        self.diagnostics = []
        self.ready = None
        self.fault = None

        # All actual Git operations are confined to the disposable repository.
        stack = ExitStack()
        self.addCleanup(stack.close)
        self._isolate_git(stack)
        self._freeze_time(stack)
        self._compose_auditor()
        self._reserve_batch()
        self._prepare_runner_inputs()

    def _isolate_git(self, stack):
        real_run = subprocess.run
        git_env = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.root),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_ALLOW_PROTOCOL": "file",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_COUNT": "0",
            "LC_ALL": "C",
        }

        def local_git(args, **kwargs):
            self.assertEqual(args[:2], ["git", "-C"])
            self.assertNotIn("env", kwargs)
            local_args = [str(self.local) if str(arg) == self.remote else str(arg) for arg in args]
            self.assertFalse(any("://" in arg or arg.startswith("git@") for arg in local_args))
            return real_run(local_args, **kwargs, env=git_env)

        stack.enter_context(
            patch("features.auditor.journal.journal_storage.subprocess.run", side_effect=local_git)
        )

    def _freeze_time(self, stack):
        # Both wall-clock and monotonic time use the same test timeline.
        test = self

        class WallClock(datetime):
            @classmethod
            def now(cls, tz=None):
                value = test.epoch + timedelta(seconds=test.elapsed)
                return value.astimezone(tz) if tz else value.replace(tzinfo=None)

        for module in (
            "features.auditor.journal.journal_model",
            "features.auditor.execution.attempt_ledger_storage",
            "features.auditor.experiment.experiment_authorization_service",
            "features.auditor.execution.execution_service",
            "features.auditor.execution.execution_runner_service",
            "features.auditor.execution.execution_publication_service",
        ):
            stack.enter_context(patch(module + ".datetime", WallClock))

    def _compose_auditor(self):
        profile = self.experiment.profile

        infrastructure_path = self.root / self.owner_directory / "infrastructure.json"
        infrastructure_bytes = encode(
            {
                "schema": "experiment-infrastructure",
                "version": 3,
                "profile_blob": profile.profile_blob,
                "workflow": asdict(self.identity),
                "runtime": {
                    "claim_wait_seconds": 150,
                    "claim_poll_seconds": 3,
                    "checkout_git_timeout_seconds": 30,
                    "transport": {"connect_timeout_seconds": 10, "request_timeout_seconds": 60},
                },
                "journal": {
                    "experiment_directory": self.owner_directory,
                    "git_timeout_seconds": 45,
                },
            }
        )
        infrastructure_path.write_bytes(infrastructure_bytes)
        trust = ExecutionTrust(
            infrastructure_path,
            digest(infrastructure_bytes),
            profile.profile_blob,
            profile.validators[0].provider.credential_ref,
        )
        files = {
            path.relative_to(self.root).as_posix(): path.read_bytes()
            for path in (self.root / "data").rglob("*")
            if path.is_file()
        }
        del files[self.profile.entry["profile"]]
        del files[self.owner_directory + "/infrastructure.json"]
        catalog = b'{"generated":[],"evidence_objects":[]}'
        (self.root / "data/manifest.json").write_bytes(catalog)
        files["data/manifest.json"] = catalog
        files["pipeline/src/runner.py"] = b"reviewed fixture code"
        seed = init_experiment_journal(
            self.local,
            experiment=self.experiment,
            identity=self.identity,
            infrastructure=infrastructure_bytes,
            experiment_directory=self.owner_directory,
            files=files,
        )
        self.revision = seed.genesis
        identity, config, runtime = ExperimentManifestService.load_infrastructure(
            trust, reviewed_revision=self.revision
        )
        self.context = ExecutionContext(identity, config, self.revision, trust, runtime)
        self.store = compose_journal(experiment=self.experiment, context=self.context)
        self.owner = compose_auditor(self.store, experiment=self.experiment, context=self.context)
        self.genesis = self.revision

    def _reserve_batch(self):
        self.approval = dict(
            approval_record(self.experiment.profile, owner=self.identity.actor),
            activation_id="test-run",
            revision=self.revision,
        )
        self.plan, receipt = self.owner.reserve(
            self.approval, expected_head=self.genesis, publication_approved=True
        )
        self.reservation = receipt["reservation_commit"]
        activation = self.owner.activate(
            self.approval, expected_head=self.reservation, publication_approved=True
        )
        self.activation = activation["activation_sha"]
        self.before = self.store.read()

    def _prepare_runner_inputs(self):
        identity = self.identity
        self.config = compose_authorization(self.experiment).build_activation(
            self.approval, self.reservation, identity=identity
        )
        self.message = build_activation_message(self.plan, self.reservation)
        self.env = {
            "GITHUB_ACTIONS": "true",
            "RUNNER_ENVIRONMENT": "github-hosted",
            "GITHUB_REPOSITORY": identity.repository,
            "GITHUB_REF": identity.ref,
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_ACTOR": identity.actor,
            "GITHUB_TRIGGERING_ACTOR": identity.actor,
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_WORKFLOW_REF": identity.workflow,
            "GITHUB_WORKFLOW_SHA": self.activation,
            "GITHUB_SHA": self.activation,
            "GITHUB_RUN_ID": "123",
            "GITHUB_JOB": identity.job_key,
            "GITHUB_EVENT_PATH": str(self.root / "event.json"),
            "RUNNER_TEMP": str(self.root),
            "AUDITOR_LIVE_ENABLED": "true",
            "AUDITOR_EXPERIMENT_DIRECTORY": self.owner_directory,
            "AUDITOR_REVIEWED_REVISION": self.revision,
            "AUDITOR_PROFILE_BLOB": self.context.deployment.profile_blob,
            "AUDITOR_INFRASTRUCTURE_SHA256": self.context.deployment.infrastructure_sha256,
            "AUDITOR_CREDENTIAL_REF": self.context.deployment.credential_ref,
        }
        self.raw_event = {
            "ref": identity.ref,
            "repository": {"full_name": identity.repository},
            "sender": {"login": identity.actor},
            "created": False,
            "deleted": False,
            "forced": False,
            "before": self.reservation,
            "after": self.activation,
            "head_commit": {"id": self.activation, "message": self.message},
        }
        self.event = {
            "repository": identity.repository,
            "ref": identity.ref,
            "actor": identity.actor,
            "event_name": "push",
            "run_attempt": 1,
            "before": self.reservation,
            "after": self.activation,
            "run_id": "123",
            "message": self.message,
        }
        self.run_record, self.job_record = workflow_records(identity, self.activation)
        self.final_run, self.final_job = workflow_records(identity, self.activation, completed=True)
        _, self.prepared = self.experiment.reconstruct(
            self.profile.source_stream, self.profile.verify_node
        )

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.elapsed += seconds

    def emit(self, line):
        if line.startswith("AUDITOR-CLAIM-READY "):
            self.assertIsNone(self.ready)
            self.ready = json.loads(line.split(" ", 1)[1])
            claim = self.owner.claim(
                self.plan,
                expected_head=self.activation,
                event=self.event,
                activation_sha=self.activation,
                run=self.run_record,
                job=self.job_record,
                publication_approved=True,
            )
            self.assertEqual({k: claim[k] for k in self.ready}, self.ready)
        else:
            self.assertTrue(line.startswith("AUDITOR-LIVE-RECEIPT "))
            self.lines.append(line)

    def read_key(self):
        batch = self.store.read()[1]["batches"][-1]
        self.assertIn("observation", batch["claim"])
        self.assertEqual(batch["claim"]["run_id"], "123")
        self.keys.append(True)
        return b"test-only-not-a-real-key"

    def transport(self, args, **kw):
        if "--version" in args:
            return SimpleNamespace(returncode=0, stdout=b"curl 8.4.0")
        self.assertEqual(len(self.keys), 1)
        raw = Path(args[args.index("--data-binary") + 1][1:]).read_bytes()
        matches = [
            p for p in self.prepared if p.body == raw and p.validator.provider.endpoint == args[-1]
        ]
        self.assertEqual(len(matches), 1)
        prepared = matches[0]
        self.calls.append(prepared.identity["request_sha256"])
        self.elapsed += 2
        if self.fault == "unavailable":
            return CurlFixture(prepared, status=b"429", body=b"")(args, **kw)
        # Live-shaped unit test records exist only in the disposable profile.
        # The real-profile rehearsal still uses its explicitly rejected marker.
        decision = {
            "relation": "equivalent",
            "grade_comparison": "same_or_overlapping",
            "rationale": "Unit test data only.",
            "left_components": ["test"],
            "right_components": ["test"],
            "evidence_ids": list(prepared.primary_ids),
        }
        return CurlFixture(prepared, body=encode(envelope(prepared, decision)))(args, **kw)

    def run_job(self, **changes):
        experiment, context = compose_workflow(root=self.root, env=self.env)
        args = dict(
            context=context,
            source_stream=self.profile.source_stream,
            verify_node=self.profile.verify_node,
            env=self.env,
            read_checkout=lambda: {
                "head": self.activation,
                "parents": [self.reservation],
                "message": self.message,
                "changes": ["A\t" + self.identity.activation_path],
            },
            read_activation=lambda _: self.config,
            read_event=lambda _: self.raw_event,
            read_key=self.read_key,
            emit=self.emit,
            transport_run=self.transport,
            clock=lambda: self.elapsed,
            sleep=self.sleep,
            diagnose=self.diagnostics.append,
        )
        compose_runner(experiment).run(**{**args, **changes})

    def record_result(self, **changes):
        def read_logs(repository, job_id):
            self.assertEqual((repository, job_id), (self.identity.repository, "456"))
            return "\n".join(self.lines)

        args = dict(
            expected_head=self.store.read()[0],
            run=self.final_run,
            job=self.final_job,
            read_job_logs=read_logs,
            publication_approved=True,
        )
        return self.owner.record_result(**{**args, **changes})

    def test_workflow_requires_independent_pins_and_owner_push(self):
        for key, value in (
            ("AUDITOR_LIVE_ENABLED", ""),
            ("AUDITOR_EXPERIMENT_DIRECTORY", ""),
            ("AUDITOR_REVIEWED_REVISION", ""),
            ("AUDITOR_PROFILE_BLOB", "0" * 64),
            ("AUDITOR_INFRASTRUCTURE_SHA256", "0" * 64),
            ("AUDITOR_CREDENTIAL_REF", ""),
            ("AUDITOR_EXPERIMENT_DIRECTORY", "data/studies/other/experiments/other"),
            ("GITHUB_EVENT_NAME", "pull_request"),
            ("GITHUB_EVENT_NAME", "workflow_dispatch"),
            ("GITHUB_REF", "refs/heads/dev"),
            ("GITHUB_RUN_ATTEMPT", "2"),
            ("GITHUB_ACTOR", "other"),
            ("GITHUB_WORKFLOW_REF", "other"),
            ("GITHUB_JOB", "verify"),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(ValidationError):
                compose_workflow(root=self.root, env=dict(self.env, **{key: value}))
        self.assertEqual(self.store.read(), self.before)
        self.assertEqual((self.keys, self.calls), ([], []))

    def test_owner_runner_finalizes_exact_batch_and_verifies_squash(self):
        experiment, context = compose_workflow(root=self.root, env=self.env)
        checkout = {
            "head": self.activation,
            "parents": [self.reservation],
            "message": self.message,
            "changes": ["A\t" + self.identity.activation_path],
        }
        with (
            patch("runner_controller.read_checkout", return_value=checkout),
            patch("runner_controller.read_event", return_value=self.raw_event),
            patch("runner_controller.read_activation", return_value=self.config),
        ):
            workflow_preflight(experiment=experiment, context=context, env=self.env)
            self.assertEqual(self.store.read(), self.before)
            self.assertEqual((self.keys, self.calls), ([], []))
            with self.assertRaises(ValidationError):
                workflow_preflight(
                    experiment=experiment,
                    context=context,
                    env=dict(self.env, GITHUB_RUN_ATTEMPT="2"),
                )
        self.run_job()
        receipt = self.record_result()

        self.assertEqual(
            self.calls,
            [attempt["identity"]["request_sha256"] for attempt in self.profile.expected_attempts()],
        )
        self.assertEqual(self.waits, [61, 61])
        self.assertEqual(len(self.keys), 1)
        self.assertEqual(receipt["totals"]["provisional"], 3)
        persisted = self.store.read_result(receipt["bundle_sha256"])
        self.assertEqual(persisted["canonical_changes"], 0)
        self.assertEqual(persisted["origin"]["job_id"], "456")
        self.assertEqual(self.store.read()[0], receipt["result_commit"])
        self.assertEqual(self.diagnostics[-1], "AUDITOR-RUNNER-PHASE receipt completed")
        doc = self._verify_squashed_inventory(receipt["result_commit"])
        self.assertEqual(sum(row["role"] == "result" for row in doc["artifacts"]), 1)

    def test_rejects_wrong_job_without_consuming_publication(self):
        self.run_job()
        claim = self.store.read()
        wrong_job = dict(self.final_job, id=457, url=self.final_job["url"].replace("/456", "/457"))

        with self.assertRaisesRegex(ValidationError, "controller_observed_job_changed"):
            self.record_result(job=wrong_job)

        self.assertEqual(self.store.read(), claim)
        receipt = self.record_result()
        self.assertEqual(receipt["totals"]["provisional"], 3)
        self.assertEqual(self.store.read()[0], receipt["result_commit"])

    def test_rejects_execution_and_publication_replay(self):
        self.run_job()
        self.record_result()
        published = self.store.read()

        with self.assertRaises(ValidationError):
            self.run_job()
        with self.assertRaises(ValidationError):
            self.record_result()

        self.assertEqual(len(self.keys), 1)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.store.read(), published)

    def test_invalid_activation_rejected_before_claim_or_key(self):
        with self.assertRaisesRegex(ValidationError, "runtime_context"):
            self.run_job(env=dict(self.env, GITHUB_RUN_ATTEMPT="2"))
        self.assertEqual(self.store.read(), self.before)
        self.assertIsNone(self.ready)
        self.assertEqual((self.keys, self.calls, self.lines), ([], [], []))

    def test_claim_published_during_journal_read(self):
        # Defer the real owner transition until after the runner has fetched
        # the reserved head but before its independent remote-head check.
        original = JournalStorage._read_head
        raced = False

        def emit(line):
            if line.startswith("AUDITOR-CLAIM-READY "):
                self.ready = json.loads(line.split(" ", 1)[1])
            else:
                self.emit(line)

        def read_head(store, directory):
            nonlocal raced
            if self.ready is not None and not raced:
                raced = True
                self.owner.claim(
                    self.plan,
                    expected_head=self.activation,
                    event=self.event,
                    activation_sha=self.activation,
                    run=self.run_record,
                    job=self.job_record,
                    publication_approved=True,
                )
            return original(store, directory)

        with patch.object(JournalStorage, "_read_head", read_head):
            self.run_job(emit=emit)

        self.assertTrue(raced)
        self.assertEqual(self.waits, [3, 61, 61])
        self.assertEqual(len(self.keys), 1)
        self.assertEqual(len(self.calls), 3)
        receipt = self.record_result()
        self.assertEqual(receipt["totals"]["provisional"], 3)
        self.assertEqual(self.diagnostics[-1], "AUDITOR-RUNNER-PHASE receipt completed")

    def test_rejects_invalid_key_after_claim_without_transport(self):
        with self.assertRaisesRegex(ValidationError, "transport_key"):
            self.run_job(read_key=lambda: b"invalid key with spaces")
        self.assertIn("claim", self.store.read()[1]["batches"][-1])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.lines, [])
        self.assertEqual(
            self.diagnostics[-1], "AUDITOR-RUNNER-PHASE credential failed transport_key"
        )

    def test_close_observed_terminal_job_and_verify_squash(self):
        self.emit(
            "AUDITOR-CLAIM-READY "
            + json.dumps(
                {
                    "run_id": "123",
                    "activation_sha": self.activation,
                    "reservation_commit": self.reservation,
                    "plan_sha256": digest(encode(self.plan)),
                }
            )
        )
        before = self.store.read()
        # A completed failed run cannot supply a valid successful receipt.
        run_record = dict(self.final_run, conclusion="failure")
        job_record = dict(self.final_job, conclusion="failure")
        receipt = self.owner.close(
            expected_head=before[0],
            reason="unknown_outcome",
            run=run_record,
            job=job_record,
            publication_approved=True,
        )
        head, state = self.store.read()
        self.assertEqual(head, receipt["closure_commit"])
        batch = state["batches"][-1]
        closure = batch["closure"]
        self.assertEqual(closure["reason"], "unknown_outcome")
        self.assertEqual(closure["observation"]["job_conclusion"], "failure")
        self.assertLess(utc(closure["closed_at"]), utc(batch["expires_at"]))
        self.assertEqual(
            {k: v for k, v in batch.items() if k != "closure"}, before[1]["batches"][-1]
        )
        self.assertEqual((self.keys, self.calls, self.lines), ([], [], []))
        with self.assertRaises(ValidationError):
            self.owner.close(
                expected_head=head,
                reason="unknown_outcome",
                run=run_record,
                job=job_record,
                publication_approved=True,
            )
        with self.assertRaisesRegex(ValidationError, "cross_activation_duplicate"):
            self.owner.reserve(
                dict(self.approval, activation_id="replay"),
                expected_head=head,
                publication_approved=True,
            )
        doc = self._verify_squashed_inventory(head)
        self.assertFalse(any(row["role"] == "result" for row in doc["artifacts"]))
        self.assertEqual((self.keys, self.calls), ([], []))

    def test_close_rejects_nonterminal_or_unrelated_job(self):
        self.emit(
            "AUDITOR-CLAIM-READY "
            + json.dumps(
                {
                    "run_id": "123",
                    "activation_sha": self.activation,
                    "reservation_commit": self.reservation,
                    "plan_sha256": digest(encode(self.plan)),
                }
            )
        )
        before = self.store.read()
        wrong_job = dict(self.final_job, id=457, url=self.final_job["url"].replace("/456", "/457"))
        for run_record, job_record in (
            (None, None),
            (self.run_record, self.job_record),
            (self.final_run, self.job_record),
            (self.run_record, self.final_job),
            (self.final_run, wrong_job),
            (dict(self.final_run, run_attempt=2), dict(self.final_job, run_attempt=2)),
        ):
            with self.subTest(run=run_record, job=job_record), self.assertRaises(ValidationError):
                self.owner.close(
                    expected_head=before[0],
                    reason="unknown_outcome",
                    run=run_record,
                    job=job_record,
                    publication_approved=True,
                )
            self.assertEqual(self.store.read(), before)
        with self.assertRaisesRegex(ValidationError, "publication_approval"):
            self.owner.close(
                expected_head=before[0],
                reason="unknown_outcome",
                run=self.final_run,
                job=self.final_job,
            )

    def test_unknown_usage_stops_tail_and_publishes_only_metadata(self):
        self.fault = "unavailable"
        self.run_job()
        receipt = self.record_result()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(receipt["totals"]["usage_unknown"], 1)
        self.assertEqual(receipt["totals"]["not_run"], 2)
        self.assertEqual(receipt["totals"]["provisional"], 0)

    def test_lost_claim_acknowledgment_burns_claim_without_transport(self):
        original = self.store._run_git

        def lost(directory, *args, **kwargs):
            value = original(directory, *args, **kwargs)
            if args[0] == "push":
                raise ValidationError("git_operation_unknown")
            return value

        self.store._run_git = lost
        try:
            with self.assertRaisesRegex(ValidationError, "git_operation_unknown"):
                self.run_job()
        finally:
            self.store._run_git = original
        self.assertIn("claim", self.store.read()[1]["batches"][-1])
        self.assertEqual((self.keys, self.calls, self.lines), ([], [], []))
        with self.assertRaises(ValidationError):
            self.owner.claim(
                self.plan,
                expected_head=self.activation,
                event=self.event,
                activation_sha=self.activation,
                run=self.run_record,
                job=self.job_record,
                publication_approved=True,
            )

    def test_existing_job_directory_rejected_before_claim(self):
        (self.root / "auditor-live-123").mkdir()
        with self.assertRaises(FileExistsError):
            self.run_job()
        self.assertEqual(self.store.read(), self.before)
        self.assertEqual((self.keys, self.calls, self.lines), ([], [], []))

    def test_invalid_result_bundle_rejected_before_push(self):
        self.run_job()
        before = self.store.read()
        candidate, bundle, _ = build_observed_result_candidate(
            before,
            run=self.final_run,
            job=self.final_job,
            read_job_logs=lambda *_: "\n".join(self.lines),
            identity=self.identity,
            experiment=self.experiment,
            github=compose_github(),
            publication=compose_publication(),
        )
        invalid = dict(bundle, canonical_changes=1)
        original = self.store._run_git
        pushes = []

        def watch(directory, *args, **kwargs):
            if args[0] == "push":
                pushes.append(args)
            return original(directory, *args, **kwargs)

        self.store._run_git = watch
        try:
            with self.assertRaisesRegex(ValidationError, "store_result_missing"):
                self.store.publish_transition(
                    expected_head=before[0],
                    publication_approved=True,
                    build=lambda *_: (candidate, invalid, None),
                    message="Invalid fixture",
                )
        finally:
            self.store._run_git = original
        self.assertEqual(pushes, [])
        self.assertEqual(self.store.read(), before)

    def test_result_bundle_cannot_be_removed_or_changed(self):
        self.run_job()
        receipt = self.record_result()
        head, _ = self.store.read()
        path = self.owner_directory + "/result-" + receipt["bundle_sha256"] + ".json"

        self._git("read-tree", head)
        self._git(
            "update-index",
            "--index-info",
            input_bytes=("0 " + "0" * 64 + "\t" + path + "\n").encode(),
        )
        missing = self._git("write-tree")
        changed = self.store._replace_tree_files(self.local, head, {path: b"{}"})
        for tree, error in ((missing, "store_result_missing"), (changed, "store_result_digest")):
            with self.subTest(error=error):
                bad = self._git("commit-tree", tree, "-p", head, "-m", "Tampered fixture")
                self._git("update-ref", self.ref, bad, head)
                try:
                    with self.assertRaisesRegex(ValidationError, error):
                        self.store.read()
                finally:
                    self._git("update-ref", self.ref, head, bad)

    def _git(self, *args, **kwargs):
        return self.store._run_git(self.local, *args, **kwargs).decode().strip()

    def _verify_squashed_inventory(self, terminal):
        receipt = self.owner.finalize_inventory(expected_head=terminal, publication_approved=True)
        final = receipt["finalization_commit"]
        manifest_path = self.owner_directory + "/manifest.json"
        self.assertEqual(self.store.read()[0], final)
        self.assertEqual(
            self._git(
                "diff-tree", "--no-commit-id", "--name-status", "-r", terminal, final
            ).splitlines(),
            [
                "A\t" + self.owner_directory + "/authorization.json",
                "A\t" + manifest_path,
                "D\t" + self.identity.activation_path,
            ],
        )
        with self.assertRaisesRegex(ValidationError, "store_finalized"):
            self.owner.finalize_inventory(expected_head=final, publication_approved=True)
        with self.assertRaises(ValidationError):
            self.owner.activate(self.approval, expected_head=final, publication_approved=True)
        dev = self._git("rev-parse", "refs/heads/dev")
        tree = self._git("rev-parse", final + "^{tree}")
        squash = self._git("commit-tree", tree, "-p", dev, "-m", "Squash fixture")
        self._git("update-ref", "refs/heads/dev", squash, dev)
        self._git("update-ref", "-d", self.ref, final)
        # Reconstruct only the permanent data snapshot, not Git history.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entries = self._git(
                "ls-tree", "-r", "--name-only", squash, self.owner_directory
            ).splitlines()
            for path in entries:
                raw = self.store._run_git(self.local, "show", squash + ":" + path)
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
            doc = verify_finalized_experiment(root, manifest_path, method=academic_alignment)
            self.assertEqual(doc["provenance"]["terminal_commit"], terminal)
            self.assertEqual(
                digest((root / manifest_path).read_bytes()), receipt["manifest_sha256"]
            )
            self.assertEqual(
                (root / self.profile.entry["profile"]).read_bytes(),
                self.experiment.profile.manifest_bytes,
            )
        # Recreating the old reviewed ref must not allow the same ID to execute.
        self._git("update-ref", self.ref, self.genesis)
        with self.assertRaisesRegex(ValidationError, "store_experiment_already_persisted"):
            self.owner.reserve(self.approval, expected_head=self.genesis, publication_approved=True)
        return doc

    def test_finalization_rejects_stale_head_and_changed_manifest(self):
        self.run_job()
        terminal = self.record_result()["result_commit"]
        with self.assertRaisesRegex(ValidationError, "store_stale_head"):
            self.owner.finalize_inventory(expected_head=self.activation, publication_approved=True)
        receipt = self.owner.finalize_inventory(expected_head=terminal, publication_approved=True)
        final = receipt["finalization_commit"]
        path = self.owner_directory + "/manifest.json"
        doc = json.loads(self.store._run_git(self.local, "show", final + ":" + path))
        doc["provenance"]["terminal_commit"] = "f" * 64
        tree = self.store._replace_tree_files(self.local, final, {path: encode(doc)})
        forged = self._git("commit-tree", tree, "-p", terminal, "-m", "Forged inventory")
        self._git("update-ref", self.ref, forged, final)
        with self.assertRaisesRegex(ValidationError, "store_finalization_binding"):
            self.store.read()
        self._git("update-ref", self.ref, final, forged)
        later = self._git(
            "commit-tree",
            self._git("rev-parse", final + "^{tree}"),
            "-p",
            final,
            "-m",
            "Disallowed later commit",
        )
        self._git("update-ref", self.ref, later, final)
        with self.assertRaisesRegex(ValidationError, "store_finalized"):
            self.store.read()

    def test_inventory_rejects_nonterminal_or_unapproved_publication(self):
        with self.assertRaisesRegex(ValidationError, "store_finalization_terminal"):
            self.owner.finalize_inventory(expected_head=self.activation, publication_approved=True)
        with self.assertRaisesRegex(ValidationError, "publication_approval"):
            self.owner.finalize_inventory(expected_head=self.activation)
        self.assertEqual(self.store.read(), self.before)

    def test_unactivated_closure_requires_original_approval(self):
        self._git("update-ref", self.ref, self.reservation, self.activation)
        terminal = self.owner.close(
            expected_head=self.reservation, reason="interrupted", publication_approved=True
        )["closure_commit"]
        with self.assertRaisesRegex(ValidationError, "store_finalization_authorization"):
            self.owner.finalize_inventory(expected_head=terminal, publication_approved=True)
        with self.assertRaises(ValidationError):
            self.owner.finalize_inventory(
                expected_head=terminal,
                approval=dict(self.approval, activation_id="other"),
                publication_approved=True,
            )
        receipt = self.owner.finalize_inventory(
            expected_head=terminal, approval=self.approval, publication_approved=True
        )
        self.assertEqual(self.store.read()[0], receipt["finalization_commit"])


class TestProfileRehearsalIntegration(unittest.TestCase):
    def test_current_synthetic_profile_keeps_offline_results_isolated(self):
        from features.auditor.tests.fixtures import DEPLOYMENT
        from features.auditor.tests.profile_fixture import ProfileFixture

        from pipeline.tests.rehearsal import verify_profile_rehearsal

        with tempfile.TemporaryDirectory() as directory:
            fixture = ProfileFixture(Path(directory), task_count=1)
            _, prepared = fixture.experiment.reconstruct(fixture.source_stream, fixture.verify_node)
            report = verify_profile_rehearsal(fixture.experiment, prepared, deployment=DEPLOYMENT)
            self.assertTrue(report["ordinary_store_rejected_fixture"])
            self.assertTrue(report["claim_replay_rejected"])
            self.assertTrue(report["publication_replay_rejected"])
            self.assertTrue(report["cross_activation_replay_rejected"])
            self.assertEqual(report["invalid_activations_rejected"], 5)
            self.assertEqual(report["provider_calls"], 0)
            self.assertEqual(report["production_journal_writes"], 0)
            self.assertIs(report["execution_authorized"], False)
            self.assertEqual(
                set(report["transport_rehearsal"]["scenarios"]),
                {"success", "unavailable", "unknown", "invalid_response", "overrun", "short_wait"},
            )
