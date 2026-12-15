import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from features.auditor.auditor_utils import ValidationError
from features.auditor.execution.attempt_ledger_storage import AttemptLedgerStorage
from features.auditor.journal import validate_batch_plan_schema
from features.auditor.tests.fixtures import EXPERIMENT
from pipeline_composition import compose_planning


def open_ledger(path, plan, *, initialize=False):
    return AttemptLedgerStorage(
        path, plan, validate_plan=validate_batch_plan_schema, initialize=initialize
    )


class TestAttemptLedgerStorage:
    @pytest.fixture(autouse=True)
    def _context(self, request):
        self.tmp = tempfile.TemporaryDirectory()
        request.addfinalizer(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "attempts.sqlite3"
        self.prepared = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]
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
        self.plan = compose_planning(EXPERIMENT).build_plan(**self.args)

    def test_reserve_rejects_reopened_or_unknown_attempt(self):
        ledger = open_ledger(self.path, self.plan, initialize=True)
        h = ledger.reserve(self.prepared[0])
        reopened = open_ledger(self.path, self.plan)
        with pytest.raises(ValidationError, match="already_reserved"):
            reopened.reserve(self.prepared[0])
        reopened.finish(h, status="transport_unknown_outcome")
        assert (
            next(r for r in reopened.snapshot() if r["request_sha256"] == h)["status"] == "unknown"
        )
        with pytest.raises(ValidationError, match="already_reserved"):
            open_ledger(self.path, self.plan).reserve(self.prepared[0])

    def test_reserve_allows_one_concurrent_winner(self):
        open_ledger(self.path, self.plan, initialize=True)

        def reserve():
            try:
                open_ledger(self.path, self.plan).reserve(self.prepared[1])
                return True
            except ValidationError:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(lambda _: reserve(), range(2))) == [False, True]

    def test_init_rejects_reset_or_changed_plan(self):
        with pytest.raises(Exception):
            open_ledger(self.path, self.plan)
        assert not self.path.exists()
        open_ledger(self.path, self.plan, initialize=True)
        with pytest.raises(FileExistsError):
            open_ledger(self.path, self.plan, initialize=True)
        with pytest.raises(ValidationError, match="plan_binding"):
            open_ledger(self.path, dict(self.plan, activation_id="different"))

    def test_reserve_rejects_expired_plan(self):
        expired = compose_planning(EXPERIMENT).build_plan(
            **dict(self.args, expires_at="2000-01-01T00:00:00+00:00")
        )
        ledger = open_ledger(self.path, expired, initialize=True)
        with pytest.raises(ValidationError, match="approval_expired"):
            ledger.reserve(self.prepared[0])

    def test_finish_preserves_overrun_and_stops_remaining(self):
        ledger = open_ledger(self.path, self.plan, initialize=True)
        h = ledger.reserve(self.prepared[0])
        ledger.finish(
            h,
            status="provisional",
            response_sha256="b" * 64,
            usage={"prompt_tokens": 10000, "completion_tokens": 1, "total_tokens": 10001},
        )
        r = next(r for r in ledger.snapshot() if r["request_sha256"] == h)
        assert r["receipt"]["reservation_exceeded"]
        assert r["status"] == "finished"
        with pytest.raises(ValidationError, match="already_reserved"):
            ledger.reserve(self.prepared[1])

    def test_init_rejects_invalid_batch_contract_without_writes(self, subtests):
        legacy = dict(self.plan, schema="yggdrasil-batch-reservation-v1")
        del legacy["version"]
        invalid = [
            legacy,
            dict(self.plan, version=True),
            dict(self.plan, version=2),
            dict(self.plan, extra=True),
        ]
        for candidate in invalid:
            with (
                subtests.test(candidate=candidate),
                pytest.raises(ValidationError, match="invalid_plan"),
            ):
                open_ledger(self.path, candidate, initialize=True)
            assert not self.path.exists()
        open_ledger(self.path, self.plan, initialize=True)
        for candidate in invalid:
            with (
                subtests.test(candidate=candidate),
                pytest.raises(ValidationError, match="invalid_plan"),
            ):
                open_ledger(self.path, candidate)
        assert (
            all(row["status"] == "pending" for row in open_ledger(self.path, self.plan).snapshot())
        )
