import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from features.auditor.auditor_utils import ValidationError, digest, encode
from features.auditor.execution.execution_service import ExecutionService
from features.auditor.tests.fixtures import EXPERIMENT, RUNTIME, envelope
from pipeline_composition import compose_planning


class TestVerifyPlan(unittest.TestCase):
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

    def test_rejects_request_over_minute_cap(self):
        # Isolate the actual executor's resource-policy check from the
        # frozen source-body validation (tested by reconstruction).
        p = self.ps[0]
        plan = self.plan([p])
        policy = replace(
            EXPERIMENT.profile.policy, max_requests=1, reserved_tokens=10000, minute_tokens=8000
        )
        fixture = SimpleNamespace(
            profile=SimpleNamespace(policy=policy, scope=EXPERIMENT.profile.scope),
            get_validators=EXPERIMENT.get_validators,
            build_reservations=lambda prepared: {p.identity["request_sha256"]: 10000},
        )
        with self.assertRaisesRegex(ValidationError, "academic_transport_budget"):
            ExecutionService(fixture, compose_planning(fixture)).verify_plan(plan, [p])


class TestExecuteBatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.prepared = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]
        self.reservations = {p.identity["request_sha256"]: 8000 for p in self.prepared}
        n = len(self.prepared)
        policy = replace(
            EXPERIMENT.profile.policy,
            max_requests=n,
            reserved_tokens=sum(self.reservations.values()),
        )
        # Only the historical source identity lookup is replaced. Planning,
        # request accounting, timing, normalization and stop logic are real.
        self.experiment = SimpleNamespace(
            profile=SimpleNamespace(policy=policy, scope=EXPERIMENT.profile.scope),
            get_validators=EXPERIMENT.get_validators,
            build_reservations=lambda _: dict(self.reservations),
            normalize=EXPERIMENT.normalize,
        )
        self.plan = compose_planning(EXPERIMENT).build_plan(
            activation_id="batch-unit-test",
            approval_ref="fixture",
            rights_ref="fixture",
            revision="a" * 64,
            expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            prepared=self.prepared,
            reservations=self.reservations,
            provider_budgets={
                policy.provider_id: {"requests": n, "tokens": policy.reserved_tokens}
            },
        )
        self.binding = {"plan_sha256": digest(encode(self.plan))}
        self.clock = 0.0
        self.calls = []
        self.waits = []

    def execute(self, *, fault=None):
        def post(p):
            self.calls.append(p.identity["request_sha256"])
            self.clock += 2
            if fault == "unknown":
                raise TimeoutError("synthetic")
            response = envelope(p)
            if fault == "overrun":
                response["usage"].update(prompt_tokens=8001, total_tokens=8021)
            return b"not-json" if fault == "invalid" else encode(response)

        def sleep(seconds):
            self.waits.append(seconds)
            self.clock += seconds - 1 if fault == "short_wait" else seconds

        return ExecutionService(self.experiment, compose_planning(self.experiment)).execute_batch(
            self.plan,
            self.prepared,
            self.binding,
            Path(self.tmp.name) / "batch.sqlite3",
            post=post,
            clock=lambda: self.clock,
            sleep=sleep,
            transport=RUNTIME.transport,
        )

    def test_orders_and_spaces_fake_transport_requests(self):
        result = self.execute()
        self.assertEqual(
            self.calls, [a["identity"]["request_sha256"] for a in self.plan["attempts"]]
        )
        self.assertEqual(self.waits, [self.experiment.profile.policy.spacing_seconds] * 2)
        self.assertEqual([r["status"] for r in result["records"]], ["provisional"] * 3)
        self.assertEqual(result["mode"], "rehearsal")
        with self.assertRaises(FileExistsError):
            self.execute()
        self.assertEqual(len(self.calls), 3)

    def test_stops_on_short_wait(self):
        result = self.execute(fault="short_wait")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.waits, [self.experiment.profile.policy.spacing_seconds])
        self.assertEqual(
            [r["status"] for r in result["records"]], ["provisional", "not_run", "not_run"]
        )

    def test_stops_on_unknown_invalid_or_overrun(self):
        for fault, status in (
            ("unknown", "transport_unknown_outcome"),
            ("invalid", "invalid_response"),
            ("overrun", "provisional"),
        ):
            with self.subTest(fault=fault):
                self.calls.clear()
                self.waits.clear()
                self.clock = 0
                (Path(self.tmp.name) / "batch.sqlite3").unlink(missing_ok=True)
                result = self.execute(fault=fault)
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(self.waits, [])
                self.assertEqual(
                    [r["status"] for r in result["records"]], [status, "not_run", "not_run"]
                )
                self.assertEqual(result["canonical_changes"], 0)
