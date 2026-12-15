import copy
import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from features.auditor.auditor_utils import ValidationError, encode
from features.auditor.journal import (
    JournalState,
    append_validated_plan,
    close_batch,
    create_initial_state,
    get_journal_state,
    index_state,
    record_result,
)
from features.auditor.tests.fixtures import EXPERIMENT, IDENTITY, MOCK_EXPERIMENT, ExecutionFixture
from pipeline_composition import compose_planning, compose_publication


class TestAppendValidatedPlan(unittest.TestCase):
    def setUp(self):
        self.p = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]
        self.now = datetime.now(timezone.utc)

    def reserve(self, state, plan=None, prepared=None):
        ps = self.p if prepared is None else prepared
        return compose_planning(MOCK_EXPERIMENT).reserve_batch(
            state, self.plan(prepared=ps) if plan is None else plan, ps, now=self.now.isoformat()
        )

    def plan(self, activation="a", prepared=None):
        ps = self.p if prepared is None else prepared
        caps = {}
        for p in ps:
            c = caps.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            c["requests"] += 1
            c["tokens"] += 10000
        return compose_planning(EXPERIMENT).build_plan(
            activation_id=activation,
            approval_ref="fixture",
            revision="a" * 64,
            expires_at=(self.now + timedelta(hours=1)).isoformat(),
            prepared=ps,
            reservations={p.identity["request_sha256"]: 10000 for p in ps},
            provider_budgets=caps,
            rights_ref="fixture",
        )

    def test_appends_entire_batch_without_raw_data(self):
        s = create_initial_state()
        t = self.reserve(s)
        self.assertEqual(s["batches"], [])
        self.assertEqual(len(t["batches"][0]["attempts"]), 3)
        self.assertEqual(len(compose_planning(MOCK_EXPERIMENT).verify_transition(s, t)), 64)
        self.assertNotIn("Add two integers", json.dumps(t))
        self.assertNotIn("approval_ref", json.dumps(t))
        with self.assertRaisesRegex(ValidationError, "journal_not_append_only"):
            compose_planning(MOCK_EXPERIMENT).verify_transition(t, s)

    def test_rejects_activation_and_semantic_replay(self):
        s = self.reserve(create_initial_state())
        with self.assertRaisesRegex(ValidationError, "activation_reused"):
            self.reserve(s)
        with self.assertRaisesRegex(ValidationError, "cross_activation_duplicate"):
            self.reserve(s, self.plan("b"))
        changed = [replace(p, body=p.body + b" ") for p in self.p]
        with self.assertRaisesRegex(ValidationError, "cross_activation_duplicate"):
            self.reserve(s, self.plan("c", changed), changed)

    def test_requires_terminal_previous_batch(self):
        s = self.reserve(create_initial_state(), self.plan("a", self.p[:1]), self.p[:1])
        with self.assertRaisesRegex(ValidationError, "journal_batch_unfinished"):
            self.reserve(s, self.plan("b", self.p[1:]), self.p[1:])
        closed = close_batch(
            s,
            reason="interrupted",
            identity_check=compose_planning(MOCK_EXPERIMENT).validate_identity,
            now=self.now.isoformat(),
        )
        planning = compose_planning(MOCK_EXPERIMENT)
        verified = planning.verify_transition(s, closed, previous_commit="a" * 64)
        self.assertEqual(len(verified), 64)
        self.assertEqual(closed["batches"][0]["attempts"], s["batches"][0]["attempts"])
        t = self.reserve(closed, self.plan("b", self.p[1:]), self.p[1:])
        self.assertEqual(len(t["batches"]), 2)
        self.assertEqual(t["batches"][0], closed["batches"][0])
        self.assertEqual(len(compose_planning(MOCK_EXPERIMENT).verify_transition(closed, t)), 64)


class TestIndexState(unittest.TestCase):
    def setUp(self):
        self.p = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]
        self.now = datetime.now(timezone.utc)

    def plan(self, activation="a", prepared=None):
        ps = self.p if prepared is None else prepared
        caps = {}
        for p in ps:
            c = caps.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            c["requests"] += 1
            c["tokens"] += 10000
        return compose_planning(EXPERIMENT).build_plan(
            activation_id=activation,
            approval_ref="fixture",
            revision="a" * 64,
            expires_at=(self.now + timedelta(hours=1)).isoformat(),
            prepared=ps,
            reservations={p.identity["request_sha256"]: 10000 for p in ps},
            provider_budgets=caps,
            rights_ref="fixture",
        )

    def reserve(self, state, plan=None, prepared=None):
        ps = self.p if prepared is None else prepared
        return compose_planning(MOCK_EXPERIMENT).reserve_batch(
            state, self.plan(prepared=ps) if plan is None else plan, ps, now=self.now.isoformat()
        )

    def test_rejects_corrupt_history(self):
        s = self.reserve(create_initial_state())
        s["batches"][0]["attempts"][0]["identity"]["model"] = "wrong"
        with self.assertRaisesRegex(ValidationError, "journal_model"):
            self.reserve(s, self.plan("b"))

    def test_rejects_legacy_and_invalid_versions(self):
        self.assertEqual(
            create_initial_state(), {"schema": "reservation-journal", "version": 2, "batches": []}
        )
        for state in (
            {"schema": "yggdrasil-cross-run-reservations-v1", "batches": []},
            {k: v for k, v in create_initial_state().items() if k != "version"},
            dict(create_initial_state(), version=True),
            dict(create_initial_state(), version=1),
            dict(create_initial_state(), version=3),
        ):
            with (
                self.subTest(state=state),
                self.assertRaisesRegex(ValidationError, "journal_schema"),
            ):
                self.reserve(state)


class TestCloseBatch(unittest.TestCase):
    def setUp(self):
        self.p = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]
        self.now = datetime.now(timezone.utc)

    def plan(self, activation="a", prepared=None):
        ps = self.p if prepared is None else prepared
        caps = {}
        for p in ps:
            c = caps.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            c["requests"] += 1
            c["tokens"] += 10000
        return compose_planning(EXPERIMENT).build_plan(
            activation_id=activation,
            approval_ref="fixture",
            revision="a" * 64,
            expires_at=(self.now + timedelta(hours=1)).isoformat(),
            prepared=ps,
            reservations={p.identity["request_sha256"]: 10000 for p in ps},
            provider_budgets=caps,
            rights_ref="fixture",
        )

    def reserve(self, state, plan=None, prepared=None):
        ps = self.p if prepared is None else prepared
        return compose_planning(MOCK_EXPERIMENT).reserve_batch(
            state, self.plan(prepared=ps) if plan is None else plan, ps, now=self.now.isoformat()
        )

    def test_does_not_refund_or_reopen(self):
        s = self.reserve(create_initial_state(), self.plan("a", self.p[:1]), self.p[:1])
        with self.assertRaisesRegex(ValidationError, "journal_closure_expiry"):
            close_batch(
                s,
                reason="expired",
                identity_check=compose_planning(MOCK_EXPERIMENT).validate_identity,
                now=self.now.isoformat(),
            )
        closed = close_batch(
            s,
            reason="interrupted",
            identity_check=compose_planning(MOCK_EXPERIMENT).validate_identity,
            now=self.now.isoformat(),
        )
        with self.assertRaisesRegex(ValidationError, "journal_batch_terminal"):
            close_batch(
                closed,
                reason="interrupted",
                identity_check=compose_planning(MOCK_EXPERIMENT).validate_identity,
                now=self.now.isoformat(),
            )
        with self.assertRaisesRegex(ValidationError, "cross_activation_duplicate"):
            self.reserve(closed, self.plan("b", self.p[:1]), self.p[:1])
        with self.assertRaisesRegex(ValidationError, "journal_not_append_only"):
            compose_planning(MOCK_EXPERIMENT).verify_transition(closed, s, previous_commit="a" * 64)


class TestValidateBatchPlanSchema(unittest.TestCase):
    def setUp(self):
        self.p = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]
        self.now = datetime.now(timezone.utc)

    def plan(self, activation="a", prepared=None):
        ps = self.p if prepared is None else prepared
        caps = {}
        for p in ps:
            c = caps.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            c["requests"] += 1
            c["tokens"] += 10000
        return compose_planning(EXPERIMENT).build_plan(
            activation_id=activation,
            approval_ref="fixture",
            revision="a" * 64,
            expires_at=(self.now + timedelta(hours=1)).isoformat(),
            prepared=ps,
            reservations={p.identity["request_sha256"]: 10000 for p in ps},
            provider_budgets=caps,
            rights_ref="fixture",
        )

    def reserve(self, state, plan=None, prepared=None):
        ps = self.p if prepared is None else prepared
        return compose_planning(MOCK_EXPERIMENT).reserve_batch(
            state, self.plan(prepared=ps) if plan is None else plan, ps, now=self.now.isoformat()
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
                    create_initial_state(),
                    candidate,
                    identity_check=compose_planning(MOCK_EXPERIMENT).validate_identity,
                    now=self.now,
                )
        state = self.reserve(create_initial_state())
        batch = state["batches"][0]
        self.assertIn("plan_sha256", batch)
        identity = batch["attempts"][0]["identity"]
        self.assertIn("protocol_id", identity)
        self.assertIn("protocol_sha256", identity)
        old = copy.deepcopy(state)
        old_batch = old["batches"][0]
        old_batch["plan_hash"] = old_batch.pop("plan_sha256")
        with self.assertRaisesRegex(ValidationError, "journal_batch"):
            index_state(old, identity_check=compose_planning(MOCK_EXPERIMENT).validate_identity)
        old = copy.deepcopy(state)
        old_identity = old["batches"][0]["attempts"][0]["identity"]
        old_identity["protocol"] = old_identity.pop("protocol_id")
        old_identity["baseline_protocol_sha256"] = old_identity.pop("protocol_sha256")
        with self.assertRaisesRegex(ValidationError, "journal_identity"):
            index_state(old, identity_check=compose_planning(MOCK_EXPERIMENT).validate_identity)


def test_lifecycle_is_derived_from_existing_evidence():
    fixture = ExecutionFixture()
    planning = compose_planning(EXPERIMENT)
    result, _ = compose_publication().build_publication(
        fixture.claimed,
        fixture.head,
        fixture.observed(),
        identity=IDENTITY,
        experiment=EXPERIMENT,
        now="2026-01-01T00:10:00+00:00",
    )
    closed = close_batch(
        fixture.reserved,
        reason="interrupted",
        identity_check=planning.validate_identity,
        now="2026-01-01T00:10:00+00:00",
    )
    cases = (
        (create_initial_state(), False, False, JournalState.UNRESERVED),
        (fixture.reserved, False, False, JournalState.RESERVED),
        (fixture.reserved, True, False, JournalState.ACTIVATED),
        (fixture.claimed, True, False, JournalState.CLAIMED),
        (result, True, False, JournalState.RESULT_RECORDED),
        (closed, False, False, JournalState.CLOSED),
        (result, False, True, JournalState.FINALIZED),
        (closed, False, True, JournalState.FINALIZED),
    )
    for state, activated, finalized, expected in cases:
        before = encode(state)
        planning.index_state(state)
        actual = get_journal_state(state, activation_present=activated, finalized=finalized)
        assert actual is expected
        assert encode(state) == before

    with pytest.raises(ValidationError, match="store_finalized_state"):
        get_journal_state(fixture.claimed, finalized=True)
    with pytest.raises(ValidationError, match="store_finalized_state"):
        get_journal_state(result, activation_present=True, finalized=True)


def test_lifecycle_rejects_replayed_claim_and_result_without_claim():
    fixture = ExecutionFixture()
    planning = compose_planning(EXPERIMENT)
    result, _ = compose_publication().build_publication(
        fixture.claimed,
        fixture.head,
        fixture.observed(),
        identity=IDENTITY,
        experiment=EXPERIMENT,
        now="2026-01-01T00:10:00+00:00",
    )
    with pytest.raises(ValidationError, match="journal_not_append_only"):
        planning.verify_transition(fixture.claimed, fixture.claimed, previous_commit=fixture.head)
    with pytest.raises(ValidationError, match="journal_not_append_only"):
        planning.verify_transition(fixture.reserved, result, previous_commit=fixture.head)


def test_record_result_owns_detached_append_only_transition():
    fixture = ExecutionFixture()
    planning = compose_planning(EXPERIMENT)
    result, pointer = compose_publication().build_publication(
        fixture.claimed,
        fixture.head,
        fixture.observed(),
        identity=IDENTITY,
        experiment=EXPERIMENT,
        now="2026-01-01T00:10:00+00:00",
    )
    original = encode(fixture.claimed)
    identity_check = planning.validate_identity
    head = fixture.head
    candidate = record_result(
        fixture.claimed, pointer, identity_check=identity_check, previous_commit=head
    )
    assert candidate == result
    assert encode(fixture.claimed) == original
    pointer["totals"]["attempts"] = 0
    assert candidate == result

    with pytest.raises(ValidationError, match="result_already_finalized"):
        record_result(candidate, pointer, identity_check=identity_check, previous_commit=head)
    with pytest.raises(ValidationError, match="result_already_finalized"):
        record_result(
            fixture.reserved, pointer, identity_check=identity_check, previous_commit=head
        )
    with pytest.raises(ValidationError, match="result_parent_binding"):
        record_result(
            fixture.claimed,
            candidate["batches"][-1]["result"],
            identity_check=planning.validate_identity,
            previous_commit="f" * 64,
        )
