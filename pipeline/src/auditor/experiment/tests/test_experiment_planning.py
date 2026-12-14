import copy
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from auditor.auditor_utils import ValidationError
from auditor.experiment import experiment_planning as planning
from auditor.journal_state import initial_state
from auditor.tests.fixtures import EXPERIMENT, MOCK_EXPERIMENT


class TestReserveBatch(unittest.TestCase):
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

    def test_rejects_tampered_plan_and_expiry(self):
        plan = self.plan()
        plan["provider_budgets"]["fixture-provider"]["requests"] = 2
        with self.assertRaisesRegex(ValidationError, "provider_budget"):
            self.reserve(initial_state(), plan)
        with self.assertRaisesRegex(ValidationError, "approval_expired"):
            planning.reserve_batch(
                initial_state(),
                self.plan(),
                self.p,
                now=(self.now + timedelta(hours=2)).isoformat(),
                experiment=MOCK_EXPERIMENT,
            )


class TestExperimentPlan(unittest.TestCase):
    def test_rejects_missing_or_synthetic_requests(self):
        p = EXPERIMENT.prepare_synthetic("validator-b")
        kwargs = dict(
            activation_id="offline-fixture",
            approval_ref="fixture",
            rights_ref="fixture",
            revision="a" * 64,
            expires_at="2099-01-01T00:00:00+00:00",
        )
        with self.assertRaisesRegex(ValidationError, "academic_request_set"):
            planning.experiment_plan([p], **kwargs, experiment=EXPERIMENT)
        with self.assertRaisesRegex(ValidationError, "academic_request_binding"):
            planning.experiment_plan([p] * 12, **kwargs, experiment=EXPERIMENT)


class TestBuildPlan(unittest.TestCase):
    def _setup_ledger(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "attempts.sqlite3"
        self.prepared = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.validators()]
        self.reservations = {p.identity["request_sha256"]: 10000 for p in self.prepared}
        self.args = dict(
            activation_id="fixture-1",
            approval_ref="fixture-only",
            revision="a" * 64,
            expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            prepared=self.prepared,
            reservations=self.reservations,
            provider_budgets={"fixture-provider": {"requests": 3, "tokens": 30000}},
            rights_ref="synthetic-only",
        )
        self.plan = planning.build_plan(**self.args, experiment=EXPERIMENT)

    def test_enforces_shared_provider_and_zero_paid_budget(self):
        self._setup_ledger()
        bad = copy.deepcopy(self.args["provider_budgets"])
        bad["fixture-provider"]["requests"] = 2
        with self.assertRaisesRegex(ValidationError, "provider_budget"):
            planning.build_plan(**dict(self.args, provider_budgets=bad), experiment=EXPERIMENT)
        with self.assertRaisesRegex(ValidationError, "paid_budget"):
            planning.build_plan(**self.args, paid_budget=1, experiment=EXPERIMENT)
        with self.assertRaisesRegex(ValidationError, "token_reservation"):
            planning.build_plan(
                **dict(self.args, reservations={k: 1 for k in self.reservations}),
                experiment=EXPERIMENT,
            )

    def test_aggregates_shared_provider_budget(self):
        p, q = [EXPERIMENT.prepare_synthetic(n) for n in ("validator-b", "validator-c")]
        plan = planning.build_plan(
            activation_id="cohort-fixture",
            approval_ref="fixture",
            rights_ref="fixture",
            revision="a" * 64,
            expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            prepared=[p, q],
            reservations={v.identity["request_sha256"]: 6000 for v in (p, q)},
            provider_budgets={"fixture-provider": {"requests": 2, "tokens": 12000}},
            experiment=EXPERIMENT,
        )
        self.assertEqual(
            plan["provider_budgets"]["fixture-provider"], {"requests": 2, "tokens": 12000}
        )
        with self.assertRaisesRegex(ValidationError, "provider_budget"):
            planning.build_plan(
                activation_id="cohort-fixture",
                approval_ref="fixture",
                rights_ref="fixture",
                revision="a" * 64,
                expires_at=plan["expires_at"],
                prepared=[p, q],
                reservations={v.identity["request_sha256"]: 6000 for v in (p, q)},
                provider_budgets={"fixture-provider": {"requests": 2, "tokens": 8000}},
                experiment=EXPERIMENT,
            )
