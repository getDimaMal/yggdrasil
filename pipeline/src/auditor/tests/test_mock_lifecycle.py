from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Lock
import unittest

from auditor.models.contracts import ValidationError
from auditor.models.integrity import encode
from auditor.tests.support.controller import run_local_mock
from auditor.storages.store import GitReservationStore
from auditor.tests.support.deployment import pilot_store
from auditor.tests.support.responses import envelope

from auditor.tests.support.journal import JournalFixture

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
        self.assertEqual(calls,["groq"])
        other=pilot_store(remote=self.fixture.remote,genesis=self.fixture.genesis)
        with self.assertRaises(ValidationError):
            self.invoke(a,"second",other,mock)
        self.assertEqual(calls,["groq"])
        self.assertFalse((Path(self.fixture.tmp.name)/"second.sqlite3").exists())

    def test_concurrent_controllers_only_one_calls_mock(self):
        a=self.args()
        barrier=Barrier(2,timeout=10)
        lock=Lock()
        calls=[]
        def worker(i):
            other=pilot_store(remote=self.fixture.remote,genesis=self.fixture.genesis)
            original=other._git
            def sync(directory,*args,**kwargs):
                if args[0]=="push":
                    barrier.wait()
                return original(directory,*args,**kwargs)
            other._git=sync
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
        original=self.fixture.store._git
        def lost(directory,*args,**kwargs):
            result=original(directory,*args,**kwargs)
            if args[0]=="push":
                raise ValidationError("git_operation_unknown")
            return result
        self.fixture.store._git=lost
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
