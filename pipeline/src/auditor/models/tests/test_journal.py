from dataclasses import replace
from datetime import datetime, timedelta, timezone
import copy
import json
import unittest

from auditor.tests.fixtures import pilot_validators, prepare_synthetic, prepare
from auditor.models.integrity import ValidationError
from auditor.tests.fixtures import build_plan
from auditor.models.journal import initial_state, close_batch, append_validated_plan, index_state
from auditor.tests.fixtures import validate_identity
from auditor.tests.fixtures import reserve_batch, verify_transition

class CrossRunJournalTests(unittest.TestCase):
    def setUp(self):
        self.p = [prepare_synthetic(n) for n in pilot_validators()]
        self.now = datetime.now(timezone.utc)
    def plan(self, activation="a", prepared=None):
        ps = self.p if prepared is None else prepared
        caps = {}
        for p in ps:
            c = caps.setdefault(p.validator.provider.id, {"requests":0,"tokens":0})
            c["requests"] += 1
            c["tokens"] += 10000
        return build_plan(activation_id=activation, approval_ref="fixture",
            revision="a"*64, expires_at=(self.now+timedelta(hours=1)).isoformat(),
            prepared=ps, reservations={p.identity["request_sha256"]:10000 for p in ps},
            provider_budgets=caps, rights_ref="fixture")
    def reserve(self, state, plan=None, prepared=None):
        ps = self.p if prepared is None else prepared
        return reserve_batch(state, self.plan(prepared=ps) if plan is None else plan,
                             ps, now=self.now.isoformat())
    def test_reserve_entire_batch_and_append_only(self):
        s = initial_state()
        t = self.reserve(s)
        self.assertEqual(s["batches"], [])
        self.assertEqual(len(t["batches"][0]["attempts"]),3)
        self.assertEqual(len(verify_transition(s,t)),64)
        self.assertNotIn("Add two integers",json.dumps(t))
        self.assertNotIn("approval_ref",json.dumps(t))
        with self.assertRaisesRegex(ValidationError,"journal_not_append_only"):
            verify_transition(t,s)
    def test_activation_and_semantic_replay(self):
        s = self.reserve(initial_state())
        with self.assertRaisesRegex(ValidationError,"activation_reused"):
            self.reserve(s)
        with self.assertRaisesRegex(ValidationError,"cross_activation_duplicate"):
            self.reserve(s,self.plan("b"))
        changed = [replace(p, body=p.body+b" ") for p in self.p]
        with self.assertRaisesRegex(ValidationError,"cross_activation_duplicate"):
            self.reserve(s,self.plan("c",changed),changed)
    def test_tampered_plan_and_expiry(self):
        plan = self.plan()
        plan["provider_budgets"]["fixture-provider"]["requests"] = 2
        with self.assertRaisesRegex(ValidationError,"provider_budget"):
            self.reserve(initial_state(),plan)
        with self.assertRaisesRegex(ValidationError,"approval_expired"):
            reserve_batch(initial_state(),self.plan(),self.p,
                          now=(self.now+timedelta(hours=2)).isoformat())
    def test_corrupt_history_cannot_be_reused(self):
        s = self.reserve(initial_state())
        s["batches"][0]["attempts"][0]["identity"]["model"]="wrong"
        with self.assertRaisesRegex(ValidationError,"journal_model"):
            self.reserve(s,self.plan("b"))
    def test_independent_batches(self):
        s = self.reserve(initial_state(),self.plan("a",self.p[:1]),self.p[:1])
        with self.assertRaisesRegex(ValidationError,"journal_batch_unfinished"):
            self.reserve(s,self.plan("b",self.p[1:]),self.p[1:])
        closed = close_batch(s, reason="interrupted", identity_check=validate_identity,
                             now=self.now.isoformat())
        self.assertEqual(len(verify_transition(s,closed,previous_commit="a"*64)),64)
        self.assertEqual(closed["batches"][0]["attempts"],s["batches"][0]["attempts"])
        t = self.reserve(closed,self.plan("b",self.p[1:]),self.p[1:])
        self.assertEqual(len(t["batches"]),2)
        self.assertEqual(t["batches"][0],closed["batches"][0])
        self.assertEqual(len(verify_transition(closed,t)),64)

    def test_closed_reservation_does_not_refund_or_reopen(self):
        s = self.reserve(initial_state(),self.plan("a",self.p[:1]),self.p[:1])
        with self.assertRaisesRegex(ValidationError,"journal_closure_expiry"):
            close_batch(s,reason="expired",identity_check=validate_identity,
                        now=self.now.isoformat())
        closed = close_batch(s,reason="interrupted",identity_check=validate_identity,
                             now=self.now.isoformat())
        with self.assertRaisesRegex(ValidationError,"journal_batch_terminal"):
            close_batch(closed,reason="interrupted",identity_check=validate_identity,
                        now=self.now.isoformat())
        with self.assertRaisesRegex(ValidationError,"cross_activation_duplicate"):
            self.reserve(closed,self.plan("b",self.p[:1]),self.p[:1])
        with self.assertRaisesRegex(ValidationError,"journal_not_append_only"):
            verify_transition(closed,s,previous_commit="a"*64)


    def test_current_journal_envelope_rejects_legacy_and_invalid_versions(self):
        self.assertEqual(initial_state(), {"schema": "reservation-journal", "version": 2, "batches": []})
        for state in ({"schema": "yggdrasil-cross-run-reservations-v1", "batches": []},
                      {k: v for k, v in initial_state().items() if k != "version"},
                      dict(initial_state(), version=True), dict(initial_state(), version=1), dict(initial_state(), version=3)):
            with self.subTest(state=state), self.assertRaisesRegex(ValidationError, "journal_schema"):
                self.reserve(state)

    def test_batch_plan_schema_rejects_old_or_malformed_envelopes(self):
        plan = self.plan()
        self.assertEqual((plan["schema"], plan["version"]), ("batch-plan", 1))
        legacy = dict(plan, schema="yggdrasil-batch-reservation-v1")
        del legacy["version"]
        missing = {k: v for k, v in plan.items() if k != "version"}
        for candidate in (legacy, missing, dict(plan, version=True),
                          dict(plan, version=2), dict(plan, version="1"), dict(plan, extra=True)):
            with self.subTest(candidate=candidate), self.assertRaisesRegex(ValidationError, "invalid_plan"):
                append_validated_plan(initial_state(), candidate, identity_check=validate_identity, now=self.now)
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
            index_state(old, identity_check=validate_identity)
        old = copy.deepcopy(state)
        old_identity = old["batches"][0]["attempts"][0]["identity"]
        old_identity["protocol"] = old_identity.pop("protocol_id")
        old_identity["baseline_protocol_sha256"] = old_identity.pop("protocol_sha256")
        with self.assertRaisesRegex(ValidationError, "journal_identity"):
            index_state(old, identity_check=validate_identity)
