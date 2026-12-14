import copy
import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import partial

from auditor.auditor_utils import ValidationError
from auditor.experiment import experiment_planning as planning
from auditor.journal_state import append_validated_plan, close_batch, index_state, initial_state
from auditor.tests.fixtures import EXPERIMENT, MOCK_EXPERIMENT


class TestAppendValidatedPlan(unittest.TestCase):
    def setUp(self):
        self.p = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.validators()]
        self.now = datetime.now(timezone.utc)

    def reserve(self, state, plan=None, prepared=None):
        ps = self.p if prepared is None else prepared
        return planning.reserve_batch(
            state,
            self.plan(prepared=ps) if plan is None else plan,
            ps,
            now=self.now.isoformat(),
            experiment=MOCK_EXPERIMENT,
        )

    def plan(self, activation="a", prepared=None):
        ps = self.p if prepared is None else prepared
        caps = {}
        for p in ps:
            c = caps.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            c["requests"] += 1
            c["tokens"] += 10000
        return planning.build_plan(
            activation_id=activation,
            approval_ref="fixture",
            revision="a" * 64,
            expires_at=(self.now + timedelta(hours=1)).isoformat(),
            prepared=ps,
            reservations={p.identity["request_sha256"]: 10000 for p in ps},
            provider_budgets=caps,
            rights_ref="fixture",
            experiment=EXPERIMENT,
        )

    def test_appends_entire_batch_without_raw_data(self):
        s = initial_state()
        t = self.reserve(s)
        self.assertEqual(s["batches"], [])
        self.assertEqual(len(t["batches"][0]["attempts"]), 3)
        self.assertEqual(len(planning.verify_transition(s, t, experiment=MOCK_EXPERIMENT)), 64)
        self.assertNotIn("Add two integers", json.dumps(t))
        self.assertNotIn("approval_ref", json.dumps(t))
        with self.assertRaisesRegex(ValidationError, "journal_not_append_only"):
            planning.verify_transition(t, s, experiment=MOCK_EXPERIMENT)

    def test_rejects_activation_and_semantic_replay(self):
        s = self.reserve(initial_state())
        with self.assertRaisesRegex(ValidationError, "activation_reused"):
            self.reserve(s)
        with self.assertRaisesRegex(ValidationError, "cross_activation_duplicate"):
            self.reserve(s, self.plan("b"))
        changed = [replace(p, body=p.body + b" ") for p in self.p]
        with self.assertRaisesRegex(ValidationError, "cross_activation_duplicate"):
            self.reserve(s, self.plan("c", changed), changed)

    def test_requires_terminal_previous_batch(self):
        s = self.reserve(initial_state(), self.plan("a", self.p[:1]), self.p[:1])
        with self.assertRaisesRegex(ValidationError, "journal_batch_unfinished"):
            self.reserve(s, self.plan("b", self.p[1:]), self.p[1:])
        closed = close_batch(
            s,
            reason="interrupted",
            identity_check=partial(planning.validate_identity, experiment=MOCK_EXPERIMENT),
            now=self.now.isoformat(),
        )
        self.assertEqual(
            len(
                planning.verify_transition(
                    s, closed, previous_commit="a" * 64, experiment=MOCK_EXPERIMENT
                )
            ),
            64,
        )
        self.assertEqual(closed["batches"][0]["attempts"], s["batches"][0]["attempts"])
        t = self.reserve(closed, self.plan("b", self.p[1:]), self.p[1:])
        self.assertEqual(len(t["batches"]), 2)
        self.assertEqual(t["batches"][0], closed["batches"][0])
        self.assertEqual(len(planning.verify_transition(closed, t, experiment=MOCK_EXPERIMENT)), 64)


class TestIndexState(unittest.TestCase):
    def setUp(self):
        self.p = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.validators()]
        self.now = datetime.now(timezone.utc)

    def plan(self, activation="a", prepared=None):
        ps = self.p if prepared is None else prepared
        caps = {}
        for p in ps:
            c = caps.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            c["requests"] += 1
            c["tokens"] += 10000
        return planning.build_plan(
            activation_id=activation,
            approval_ref="fixture",
            revision="a" * 64,
            expires_at=(self.now + timedelta(hours=1)).isoformat(),
            prepared=ps,
            reservations={p.identity["request_sha256"]: 10000 for p in ps},
            provider_budgets=caps,
            rights_ref="fixture",
            experiment=EXPERIMENT,
        )

    def reserve(self, state, plan=None, prepared=None):
        ps = self.p if prepared is None else prepared
        return planning.reserve_batch(
            state,
            self.plan(prepared=ps) if plan is None else plan,
            ps,
            now=self.now.isoformat(),
            experiment=MOCK_EXPERIMENT,
        )

    def test_rejects_corrupt_history(self):
        s = self.reserve(initial_state())
        s["batches"][0]["attempts"][0]["identity"]["model"] = "wrong"
        with self.assertRaisesRegex(ValidationError, "journal_model"):
            self.reserve(s, self.plan("b"))

    def test_rejects_legacy_and_invalid_versions(self):
        self.assertEqual(
            initial_state(), {"schema": "reservation-journal", "version": 2, "batches": []}
        )
        for state in (
            {"schema": "yggdrasil-cross-run-reservations-v1", "batches": []},
            {k: v for k, v in initial_state().items() if k != "version"},
            dict(initial_state(), version=True),
            dict(initial_state(), version=1),
            dict(initial_state(), version=3),
        ):
            with (
                self.subTest(state=state),
                self.assertRaisesRegex(ValidationError, "journal_schema"),
            ):
                self.reserve(state)


class TestCloseBatch(unittest.TestCase):
    def setUp(self):
        self.p = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.validators()]
        self.now = datetime.now(timezone.utc)

    def plan(self, activation="a", prepared=None):
        ps = self.p if prepared is None else prepared
        caps = {}
        for p in ps:
            c = caps.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            c["requests"] += 1
            c["tokens"] += 10000
        return planning.build_plan(
            activation_id=activation,
            approval_ref="fixture",
            revision="a" * 64,
            expires_at=(self.now + timedelta(hours=1)).isoformat(),
            prepared=ps,
            reservations={p.identity["request_sha256"]: 10000 for p in ps},
            provider_budgets=caps,
            rights_ref="fixture",
            experiment=EXPERIMENT,
        )

    def reserve(self, state, plan=None, prepared=None):
        ps = self.p if prepared is None else prepared
        return planning.reserve_batch(
            state,
            self.plan(prepared=ps) if plan is None else plan,
            ps,
            now=self.now.isoformat(),
            experiment=MOCK_EXPERIMENT,
        )

    def test_does_not_refund_or_reopen(self):
        s = self.reserve(initial_state(), self.plan("a", self.p[:1]), self.p[:1])
        with self.assertRaisesRegex(ValidationError, "journal_closure_expiry"):
            close_batch(
                s,
                reason="expired",
                identity_check=partial(planning.validate_identity, experiment=MOCK_EXPERIMENT),
                now=self.now.isoformat(),
            )
        closed = close_batch(
            s,
            reason="interrupted",
            identity_check=partial(planning.validate_identity, experiment=MOCK_EXPERIMENT),
            now=self.now.isoformat(),
        )
        with self.assertRaisesRegex(ValidationError, "journal_batch_terminal"):
            close_batch(
                closed,
                reason="interrupted",
                identity_check=partial(planning.validate_identity, experiment=MOCK_EXPERIMENT),
                now=self.now.isoformat(),
            )
        with self.assertRaisesRegex(ValidationError, "cross_activation_duplicate"):
            self.reserve(closed, self.plan("b", self.p[:1]), self.p[:1])
        with self.assertRaisesRegex(ValidationError, "journal_not_append_only"):
            planning.verify_transition(
                closed, s, previous_commit="a" * 64, experiment=MOCK_EXPERIMENT
            )


class TestValidateBatchPlanSchema(unittest.TestCase):
    def setUp(self):
        self.p = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.validators()]
        self.now = datetime.now(timezone.utc)

    def plan(self, activation="a", prepared=None):
        ps = self.p if prepared is None else prepared
        caps = {}
        for p in ps:
            c = caps.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            c["requests"] += 1
            c["tokens"] += 10000
        return planning.build_plan(
            activation_id=activation,
            approval_ref="fixture",
            revision="a" * 64,
            expires_at=(self.now + timedelta(hours=1)).isoformat(),
            prepared=ps,
            reservations={p.identity["request_sha256"]: 10000 for p in ps},
            provider_budgets=caps,
            rights_ref="fixture",
            experiment=EXPERIMENT,
        )

    def reserve(self, state, plan=None, prepared=None):
        ps = self.p if prepared is None else prepared
        return planning.reserve_batch(
            state,
            self.plan(prepared=ps) if plan is None else plan,
            ps,
            now=self.now.isoformat(),
            experiment=MOCK_EXPERIMENT,
        )

    def test_rejects_old_and_malformed_envelopes_and_identities(self):
        plan = self.plan()
        self.assertEqual((plan["schema"], plan["version"]), ("batch-plan", 1))
        legacy = dict(plan, schema="yggdrasil-batch-reservation-v1")
        del legacy["version"]
        missing = {k: v for k, v in plan.items() if k != "version"}
        for candidate in (
            legacy,
            missing,
            dict(plan, version=True),
            dict(plan, version=2),
            dict(plan, version="1"),
            dict(plan, extra=True),
        ):
            with (
                self.subTest(candidate=candidate),
                self.assertRaisesRegex(ValidationError, "invalid_plan"),
            ):
                append_validated_plan(
                    initial_state(),
                    candidate,
                    identity_check=partial(planning.validate_identity, experiment=MOCK_EXPERIMENT),
                    now=self.now,
                )
        state = self.reserve(initial_state())
        batch = state["batches"][0]
        self.assertIn("plan_sha256", batch)
        identity = batch["attempts"][0]["identity"]
        self.assertIn("protocol_id", identity)
        self.assertIn("protocol_sha256", identity)
        old = copy.deepcopy(state)
        old_batch = old["batches"][0]
        old_batch["plan_hash"] = old_batch.pop("plan_sha256")
        with self.assertRaisesRegex(ValidationError, "journal_batch"):
            index_state(
                old, identity_check=partial(planning.validate_identity, experiment=MOCK_EXPERIMENT)
            )
        old = copy.deepcopy(state)
        old_identity = old["batches"][0]["attempts"][0]["identity"]
        old_identity["protocol"] = old_identity.pop("protocol_id")
        old_identity["baseline_protocol_sha256"] = old_identity.pop("protocol_sha256")
        with self.assertRaisesRegex(ValidationError, "journal_identity"):
            index_state(
                old, identity_check=partial(planning.validate_identity, experiment=MOCK_EXPERIMENT)
            )
