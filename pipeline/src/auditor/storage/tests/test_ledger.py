import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from auditor.tests.fixtures import pilot_validators, prepare_synthetic
from auditor.models.integrity import ValidationError
from auditor.storage.ledger import AttemptLedger
from auditor.tests.fixtures import build_plan

class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "attempts.sqlite3"
        self.prepared = [prepare_synthetic(n) for n in pilot_validators()]
        self.reservations = {p.identity["request_sha256"]: 10000 for p in self.prepared}
        self.args = dict(activation_id="fixture-1", approval_ref="fixture-only",
                         revision="a"*64, expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
                         prepared=self.prepared, reservations=self.reservations,
                         provider_budgets={"fixture-provider":{"requests":3,"tokens":30000}},
                         rights_ref="synthetic-only")
        self.plan = build_plan(**self.args)

    def test_shared_provider_budget_and_zero_paid_budget(self):
        bad = copy.deepcopy(self.args["provider_budgets"])
        bad["fixture-provider"]["requests"] = 2
        with self.assertRaisesRegex(ValidationError, "provider_budget"):
            build_plan(**dict(self.args, provider_budgets=bad))
        with self.assertRaisesRegex(ValidationError, "paid_budget"):
            build_plan(**self.args, paid_budget=1)
        with self.assertRaisesRegex(ValidationError, "token_reservation"):
            build_plan(**dict(self.args, reservations={k:1 for k in self.reservations}))

    def test_reopen_and_unknown_hold(self):
        ledger = AttemptLedger(self.path, self.plan, initialize=True)
        h = ledger.reserve(self.prepared[0])
        reopened = AttemptLedger(self.path, self.plan)
        with self.assertRaisesRegex(ValidationError, "already_reserved"):
            reopened.reserve(self.prepared[0])
        reopened.finish(h, status="transport_unknown_outcome")
        self.assertEqual(next(r for r in reopened.snapshot() if r["request_sha256"]==h)["status"], "unknown")
        with self.assertRaisesRegex(ValidationError, "already_reserved"):
            AttemptLedger(self.path, self.plan).reserve(self.prepared[0])

    def test_concurrent_reservation(self):
        AttemptLedger(self.path, self.plan, initialize=True)
        def reserve():
            try:
                AttemptLedger(self.path, self.plan).reserve(self.prepared[1])
                return True
            except ValidationError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _:reserve(), range(2))), [False, True])

    def test_no_implicit_reset_or_plan_change(self):
        with self.assertRaises(Exception):
            AttemptLedger(self.path, self.plan)
        self.assertFalse(self.path.exists())
        AttemptLedger(self.path, self.plan, initialize=True)
        with self.assertRaises(FileExistsError):
            AttemptLedger(self.path, self.plan, initialize=True)
        with self.assertRaisesRegex(ValidationError, "plan_binding"):
            AttemptLedger(self.path, dict(self.plan, activation_id="different"))

    def test_expired_and_unapproved(self):
        expired = build_plan(**dict(self.args, expires_at="2000-01-01T00:00:00+00:00"))
        ledger = AttemptLedger(self.path, expired, initialize=True)
        with self.assertRaisesRegex(ValidationError, "approval_expired"):
            ledger.reserve(self.prepared[0])

    def test_overrun_stops_remaining_and_preserves_metadata(self):
        ledger = AttemptLedger(self.path, self.plan, initialize=True)
        h = ledger.reserve(self.prepared[0])
        ledger.finish(h, status="provisional", response_sha256="b"*64,
                      usage={"prompt_tokens":10000,"completion_tokens":1,"total_tokens":10001})
        r = next(r for r in ledger.snapshot() if r["request_sha256"] == h)
        self.assertTrue(r["receipt"]["reservation_exceeded"])
        self.assertEqual(r["status"], "finished")
        with self.assertRaisesRegex(ValidationError, "already_reserved"):
            ledger.reserve(self.prepared[1])

    def test_invalid_batch_contract_cannot_initialize_or_reopen_ledger(self):
        legacy = dict(self.plan, schema="yggdrasil-batch-reservation-v1")
        del legacy["version"]
        invalid = [legacy, dict(self.plan, version=True), dict(self.plan, version=2),
                   dict(self.plan, extra=True)]
        for candidate in invalid:
            with self.subTest(candidate=candidate), self.assertRaisesRegex(ValidationError, "invalid_plan"):
                AttemptLedger(self.path, candidate, initialize=True)
            self.assertFalse(self.path.exists())
        AttemptLedger(self.path, self.plan, initialize=True)
        for candidate in invalid:
            with self.subTest(candidate=candidate), self.assertRaisesRegex(ValidationError, "invalid_plan"):
                AttemptLedger(self.path, candidate)
        self.assertTrue(all(row["status"] == "pending" for row in AttemptLedger(self.path, self.plan).snapshot()))
