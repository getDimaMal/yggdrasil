import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from auditor.protocols.wa_va_multi_agent_v1 import legacy_validators, prepare_synthetic
from auditor.models.contracts import ValidationError
from auditor.storages.ledger import Ledger
from auditor.services.planning import make_plan

class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "attempts.sqlite3"
        self.prepared = [prepare_synthetic(n) for n in legacy_validators()]
        self.reservations = {p.identity["request_sha256"]: 10000 for p in self.prepared}
        self.args = dict(activation_id="fixture-1", approval_ref="fixture-only",
                         revision="a"*64, expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
                         prepared=self.prepared, reservations=self.reservations,
                         provider_budgets={"groq":{"requests":1,"tokens":10000},
                                           "openrouter":{"requests":2,"tokens":20000}},
                         rights_ref="synthetic-only")
        self.plan = make_plan(**self.args)

    def test_shared_provider_budget_and_zero_paid_budget(self):
        bad = copy.deepcopy(self.args["provider_budgets"])
        bad["openrouter"]["requests"] = 1
        with self.assertRaisesRegex(ValidationError, "provider_budget"):
            make_plan(**dict(self.args, provider_budgets=bad))
        with self.assertRaisesRegex(ValidationError, "paid_budget"):
            make_plan(**self.args, paid_budget=1)
        with self.assertRaisesRegex(ValidationError, "token_reservation"):
            make_plan(**dict(self.args, reservations={k:1 for k in self.reservations}))

    def test_reopen_and_unknown_hold(self):
        ledger = Ledger(self.path, self.plan, initialize=True)
        h = ledger.reserve(self.prepared[0])
        reopened = Ledger(self.path, self.plan)
        with self.assertRaisesRegex(ValidationError, "already_reserved"):
            reopened.reserve(self.prepared[0])
        reopened.finish(h, status="transport_unknown_outcome")
        self.assertEqual(next(r for r in reopened.snapshot() if r["request_sha256"]==h)["status"], "unknown")
        with self.assertRaisesRegex(ValidationError, "already_reserved"):
            Ledger(self.path, self.plan).reserve(self.prepared[0])

    def test_concurrent_reservation(self):
        Ledger(self.path, self.plan, initialize=True)
        def reserve():
            try:
                Ledger(self.path, self.plan).reserve(self.prepared[1])
                return True
            except ValidationError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _:reserve(), range(2))), [False, True])

    def test_no_implicit_reset_or_plan_change(self):
        with self.assertRaises(Exception):
            Ledger(self.path, self.plan)
        self.assertFalse(self.path.exists())
        Ledger(self.path, self.plan, initialize=True)
        with self.assertRaises(FileExistsError):
            Ledger(self.path, self.plan, initialize=True)
        with self.assertRaisesRegex(ValidationError, "plan_binding"):
            Ledger(self.path, dict(self.plan, activation_id="different"))

    def test_expired_and_unapproved(self):
        expired = make_plan(**dict(self.args, expires_at="2000-01-01T00:00:00+00:00"))
        ledger = Ledger(self.path, expired, initialize=True)
        with self.assertRaisesRegex(ValidationError, "approval_expired"):
            ledger.reserve(self.prepared[0])

    def test_overrun_stops_remaining_and_preserves_metadata(self):
        ledger = Ledger(self.path, self.plan, initialize=True)
        h = ledger.reserve(self.prepared[0])
        ledger.finish(h, status="provisional", response_sha256="b"*64,
                      usage={"prompt_tokens":10000,"completion_tokens":1,"total_tokens":10001})
        r = next(r for r in ledger.snapshot() if r["request_sha256"] == h)
        self.assertTrue(r["receipt"]["reservation_exceeded"])
        self.assertEqual(r["status"], "finished")
        with self.assertRaisesRegex(ValidationError, "already_reserved"):
            ledger.reserve(self.prepared[1])
