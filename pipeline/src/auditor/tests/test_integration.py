from datetime import datetime,timedelta,timezone
from pathlib import Path
import unittest

from auditor.tests.fixtures import pilot_validators, prepare_synthetic
from auditor.models.integrity import ValidationError
from auditor.tests.fixtures import ACTOR, BRANCH, REPOSITORY, activation_message
from auditor.storage.journal import GitJournal
from auditor.tests.fixtures import pilot_store
from auditor.tests.fixtures import build_plan
from auditor.tests.rehearsal import simulate_full_batch

from auditor.tests.fixtures import JournalFixture

class FullIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = JournalFixture(self.addCleanup)

    def args(self):
        ps=[prepare_synthetic(n) for n in pilot_validators()]
        caps={"fixture-provider":{"requests":3,"tokens":24000}}
        plan=build_plan(activation_id="full-fixture",approval_ref="fixture",
            rights_ref="fixture",revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=ps,reservations={p.identity["request_sha256"]:
                8000 for p in ps},
            provider_budgets=caps)
        r=self.fixture.store.reserve(plan,ps,expected_head=self.fixture.genesis,publication_approved=True)
        head=r["reservation_commit"]
        event=dict(repository=REPOSITORY,ref=BRANCH,actor=ACTOR,event_name="push",
            run_attempt=1,before=plan["revision"],after="b"*64,run_id="123",
            message=activation_message(plan,head))
        return dict(store=self.fixture.store,plan=plan,prepared=ps,reservation_commit=head,
            activation_sha="b"*64,event=event,ledger_path=Path(self.fixture.tmp.name)/"full.sqlite3")

    def test_three_models_complete_and_replay_rejected(self):
        a=self.args()
        r=simulate_full_batch(**a)
        self.assertEqual(r["fixture_calls"],list(pilot_validators()))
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


from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
from auditor.models.integrity import encode
from auditor.tests.rehearsal import run_local_mock
from auditor.tests.fixtures import envelope

class MockLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.fixture = JournalFixture(self.addCleanup)

    def args(self):
        a = self.fixture.setup_reservation()
        del a["publication_approved"]
        return a

    def invoke(self, a, name="one", store=None, callback=None):
        return run_local_mock(**a,store=self.fixture.store if store is None else store,
            ledger_path=Path(self.fixture.tmp.name)/(name+".sqlite3"),
            mock_transport=callback if callback is not None else
                lambda p:encode(envelope(p)))

    def test_claim_then_execute_and_replay_on_new_ledger(self):
        a=self.args()
        calls=[]
        def mock(p):
            calls.append(p.validator.id)
            return encode(envelope(p))
        r=self.invoke(a,callback=mock)
        self.assertEqual(r["records"][0]["status"],"provisional")
        self.assertEqual(r["canonical_changes"],0)
        self.assertEqual(r["binding"]["claim_commit"],self.fixture.store.read()[0])
        self.assertEqual(calls,["validator-a"])
        other=pilot_store(remote=self.fixture.remote,genesis=self.fixture.genesis)
        with self.assertRaises(ValidationError):
            self.invoke(a,"second",other,mock)
        self.assertEqual(calls,["validator-a"])
        self.assertFalse((Path(self.fixture.tmp.name)/"second.sqlite3").exists())

    def test_concurrent_controllers_only_one_calls_mock(self):
        a=self.args()
        barrier=Barrier(2,timeout=10)
        lock=Lock()
        calls=[]
        def worker(i):
            other=pilot_store(remote=self.fixture.remote,genesis=self.fixture.genesis)
            original=other._run_git
            def sync(directory,*args,**kwargs):
                if args[0]=="push":
                    barrier.wait()
                return original(directory,*args,**kwargs)
            other._run_git=sync
            def mock(p):
                with lock:
                    calls.append(i)
                return encode(envelope(p))
            try:
                return self.invoke(a,str(i),other,mock)
            except ValidationError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(worker,range(2)))
        self.assertEqual(sum(x is not None for x in results),1)
        self.assertEqual(len(calls),1)

    def test_lost_claim_ack_prevents_any_mock_and_retry(self):
        a=self.args()
        original=self.fixture.store._run_git
        def lost(directory,*args,**kwargs):
            result=original(directory,*args,**kwargs)
            if args[0]=="push":
                raise ValidationError("git_operation_unknown")
            return result
        self.fixture.store._run_git=lost
        def forbidden(p):
            self.fail("unexpected callback")
        with self.assertRaisesRegex(ValidationError,"git_operation_unknown"):
            self.invoke(a,callback=forbidden)
        other=pilot_store(remote=self.fixture.remote,genesis=self.fixture.genesis)
        self.assertIn("claim",other.read()[1]["batches"][-1])
        with self.assertRaises(ValidationError):
            self.invoke(a,"second",other,forbidden)

    def test_failed_mock_is_not_resumable(self):
        a=self.args()
        def fail(p):
            raise TimeoutError("fixture")
        r=self.invoke(a,callback=fail)
        self.assertEqual(r["records"][0]["status"],"transport_unknown_outcome")
        with self.assertRaises(ValidationError):
            self.invoke(a,"retry")

    def test_invalid_event_and_existing_ledger_do_not_consume(self):
        a=self.args()
        with self.assertRaisesRegex(ValidationError,"gate_event"):
            self.invoke(dict(a,event=dict(a["event"],run_attempt=2)))
        (Path(self.fixture.tmp.name)/"one.sqlite3").touch()
        with self.assertRaisesRegex(ValidationError,"mock_ledger_exists"):
            self.invoke(a)
        self.assertEqual(self.fixture.store.read()[0],a["reservation_commit"])

    def test_production_remote_disabled(self):
        a=self.args()
        with self.assertRaisesRegex(ValidationError,"local_mock_only"):
            self.invoke(a,store=pilot_store())
        self.assertEqual(self.fixture.store.read()[0],a["reservation_commit"])
