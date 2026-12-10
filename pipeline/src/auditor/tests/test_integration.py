from datetime import datetime,timedelta,timezone
from pathlib import Path
import unittest

from auditor.protocols.wa_va_multi_agent_v1 import legacy_validators, prepare_synthetic
from auditor.models.contracts import ValidationError
from auditor.tests.support.deployment import ACTOR, BRANCH, REPOSITORY, activation_message
from auditor.storages.store import GitReservationStore
from auditor.tests.support.deployment import pilot_store
from auditor.services.planning import make_plan
from auditor.tests.support.integration import simulate_full_batch

from auditor.tests.support.journal import JournalFixture

class FullIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = JournalFixture(self.addCleanup)

    def args(self):
        ps=[prepare_synthetic(n) for n in legacy_validators()]
        caps={"groq":{"requests":1,"tokens":8000},
              "openrouter":{"requests":2,"tokens":20000}}
        plan=make_plan(activation_id="full-fixture",approval_ref="fixture",
            rights_ref="fixture",revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=ps,reservations={p.identity["request_sha256"]:
                8000 if p.validator.provider.id=="groq" else 10000 for p in ps},
            provider_budgets=caps)
        r=self.fixture.store.reserve(plan,ps,expected_head=self.fixture.genesis,publication_approved=True)
        head=r["reservation_commit"]
        event=dict(repository=REPOSITORY,ref=BRANCH,actor=ACTOR,event_name="push",
            run_attempt=1,before=plan["revision"],after="b"*64,run_id="123",
            message=activation_message(plan,head))
        return dict(store=self.fixture.store,plan=plan,prepared=ps,reservation_commit=head,
            activation_sha="b"*64,event=event,ledger_path=Path(self.fixture.tmp.name)/"full.sqlite3",
            minute_limits=caps)

    def test_three_models_complete_and_replay_rejected(self):
        a=self.args()
        r=simulate_full_batch(**a)
        self.assertEqual(r["fixture_calls"],list(legacy_validators()))
        self.assertEqual(r["inference_calls"],0)
        self.assertEqual(r["receipt"]["totals"]["provisional"],3)
        self.assertEqual(r["receipt"]["totals"]["reported_tokens"],90)
        with self.assertRaises(ValidationError):
            simulate_full_batch(**{**a,"ledger_path":Path(self.fixture.tmp.name)/"replay.sqlite3"})

    def test_http_failure_stops_and_is_persisted(self):
        r=simulate_full_batch(**self.args(),fault="unavailable")
        self.assertEqual(len(r["fixture_calls"]),1)
        self.assertEqual([x["status"] for x in r["records"]],
                         ["unavailable","not_run","not_run"])
        self.assertEqual(r["receipt"]["totals"]["usage_unknown"],1)

    def test_invalid_response_stops_and_is_persisted(self):
        r=simulate_full_batch(**self.args(),fault="invalid_response")
        self.assertEqual(len(r["fixture_calls"]),1)
        self.assertEqual(r["records"][0]["status"],"invalid_response")
        self.assertEqual(r["receipt"]["totals"]["not_run"],2)

    def test_overrun_stops_and_is_persisted(self):
        r=simulate_full_batch(**self.args(),fault="overrun")
        self.assertEqual(len(r["fixture_calls"]),1)
        self.assertEqual(r["receipt"]["totals"]["overruns"],1)
        self.assertEqual(r["receipt"]["totals"]["not_run"],2)

    def test_production_remote_rejected_before_execution(self):
        a=self.args()
        with self.assertRaisesRegex(ValidationError,"local_mock_only"):
            simulate_full_batch(**{**a,"store":pilot_store()})
