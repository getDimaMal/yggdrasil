from dataclasses import replace
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from pathlib import Path
import unittest
from auditor.tests.fixtures import pilot_validators
from auditor.tests.fixtures import prepare_synthetic
from auditor.models.integrity import ValidationError
from auditor.models.integrity import encode
from auditor.tests.fixtures import build_plan
from auditor.tests.fixtures import _curl_once
from auditor.tests.fixtures import CurlFixture
from auditor.storage.ledger import AttemptLedger
import tempfile
from auditor.tests.fixtures import envelope
from auditor.models.integrity import digest
import copy
from auditor.models.journal import initial_state
from auditor.tests.fixtures import reserve_batch
from auditor.tests.fixtures import activation_message
from auditor.tests.fixtures import validate_mock_gate
from auditor.tests.fixtures import REPOSITORY
from auditor.tests.fixtures import BRANCH
from auditor.tests.fixtures import ACTOR
from auditor.tests.rehearsal import simulate_batch
from unittest.mock import patch
from auditor.tests.rehearsal import reserve_frozen_local
from auditor.tests.fixtures import _fixture_store
from auditor.tests.fixtures import GENESIS
from auditor.tests.fixtures import REMOTE
from auditor.tests.rehearsal import AcademicFixtureStore
from auditor.tests.fixtures import pilot_store
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from auditor.models.integrity import utc
from auditor.tests.fixtures import JournalFixture
import json
from auditor.tests.fixtures import protocol
from auditor.tests.fixtures import compare
from auditor.tests.fixtures import normalize
from auditor.tests.fixtures import validate_identity
from auditor.tests.rehearsal import simulate_full_batch
from threading import Lock
from auditor.tests.rehearsal import run_local_mock
from auditor.services.authorization import verify_claim_readback
from auditor.tests.fixtures import MOCK_EXPERIMENT, IDENTITY
from auditor.models.integrity import digest, encode


class TestMockTransport(unittest.TestCase):
    def setUp(self):
        self.ps = [prepare_synthetic(n) for n in pilot_validators()]
        self.key = "fixture-not-a-real-key"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_rejects_changed_payload_endpoint_and_scope(self):
        p = self.ps[0]
        f = CurlFixture(p)
        for changed in (replace(p,body=p.body+b" "),
                        replace(p,scope="fixture_alignment"),
                        replace(p,validator=replace(p.validator,provider=replace(p.validator.provider,endpoint="https://invalid.example")))):
            with self.assertRaisesRegex(ValidationError,"transport_synthetic_only"):
                _curl_once(changed,self.key,run=f)
        self.assertEqual(f.calls,[])


class TestPlanLedgerIntegration(unittest.TestCase):
    def setUp(self):
        self.ps = [prepare_synthetic(n) for n in pilot_validators()]
        self.key = "fixture-not-a-real-key"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def plan(self, ps, caps=None, *, tokens=10000):
        totals = {}
        for p in ps:
            c = totals.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            c["requests"] += 1
            c["tokens"] += tokens
        return build_plan(activation_id="transport-fixture", approval_ref="fixture",
            rights_ref="fixture", revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=ps, reservations={p.identity["request_sha256"]:tokens for p in ps},
            provider_budgets=totals if caps is None else caps)

    def test_enforces_shared_budget_and_durable_replay(self):
        # Plan aggregation and durable replay protection use the real
        # production planner/ledger, not a second in-memory rate limiter.
        a,b = self.ps[1:]
        provider = a.validator.provider.id
        self.assertEqual(provider,b.validator.provider.id)
        with self.assertRaisesRegex(ValidationError,"provider_budget"):
            self.plan([a,b],{provider:{"requests":1,"tokens":10000}})
        plan = self.plan([a,b])
        ledger = AttemptLedger(Path(self.tmp.name)/"replay.sqlite3",plan,initialize=True)
        ledger.reserve(a)
        with self.assertRaisesRegex(ValidationError,"attempt_already_reserved"):
            ledger.reserve(a)
        ledger.reserve(b)
        self.assertEqual(sum(r["status"]=="reserved" for r in ledger.snapshot()),2)


class TestMockExecution(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p=[prepare_synthetic(n) for n in pilot_validators()]
        self.plan=build_plan(activation_id="fixture",approval_ref="mock",
            revision="a"*64,expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=self.p,reservations={p.identity["request_sha256"]:10000 for p in self.p},
            provider_budgets={"fixture-provider":{"requests":3,"tokens":30000}},rights_ref="mock")
        self.sha="b"*64
        self.reservation="c"*64
        self.state=reserve_batch(initial_state(),self.plan,self.p)
        self.event=dict(repository=REPOSITORY,ref=BRANCH,actor=ACTOR,event_name="push",
            run_attempt=1,before=self.plan["revision"],after=self.sha,run_id="123",
            message=activation_message(self.plan,self.reservation))
        self.args=dict(plan=self.plan,prepared=self.p,journal_snapshot=(self.reservation,self.state),
            reservation_commit=self.reservation,activation_sha=self.sha,event=self.event)
        self.path=Path(self.tmp.name)/"mock.sqlite3"

    def simulate(self,callback,**changes):
        return simulate_batch(**{**self.args,"ledger_path":self.path,"mock_transport":callback,**changes})

    def test_persists_mock_receipts_without_replay(self):
        calls=[]
        def mock(p):
            calls.append(p.validator.id)
            return encode(envelope(p))
        r=self.simulate(mock)
        self.assertEqual(calls,list(pilot_validators()))
        self.assertEqual(r["mode"],"mock")
        self.assertEqual(r["canonical_changes"],0)
        self.assertEqual(r["binding"]["reservation_commit"],self.reservation)
        self.assertTrue(all(x["status"]=="provisional" for x in r["records"]))
        self.assertTrue(all(x["status"]=="finished" for x in r["ledger"]))
        with self.assertRaises(FileExistsError):
            self.simulate(mock)
        self.assertEqual(len(calls),3)

    def test_stops_after_unknown_outcome(self):
        calls=[]
        def unknown(p):
            calls.append(p.validator.id)
            raise TimeoutError("not logged")
        r=self.simulate(unknown)
        self.assertEqual(len(calls),1)
        self.assertEqual([x["status"] for x in r["records"]],
                         ["transport_unknown_outcome","not_run","not_run"])
        self.assertEqual(sum(x["status"]=="unknown" for x in r["ledger"]),1)

    def test_stops_after_invalid_response(self):
        calls=[]
        def invalid(p):
            calls.append(p.validator.id)
            return b"not-json"
        r=self.simulate(invalid)
        self.assertEqual(len(calls),1)
        self.assertEqual([x["status"] for x in r["records"]],
                         ["invalid_response","not_run","not_run"])

    def test_stops_after_usage_overrun(self):
        calls=[]
        def overrun(p):
            calls.append(p.validator.id)
            e=envelope(p)
            e["usage"].update(prompt_tokens=10001,completion_tokens=1,total_tokens=10002)
            return encode(e)
        r=self.simulate(overrun)
        self.assertEqual(len(calls),1)
        self.assertEqual([x["status"] for x in r["records"]],
                         ["provisional","not_run","not_run"])
        self.assertTrue(any(x["receipt"] and x["receipt"]["reservation_exceeded"] for x in r["ledger"]))


class TestLocalRehearsalIsolation(unittest.TestCase):
    def test_reserve_rejects_remote_before_io(self):
        store = pilot_store()
        with patch.object(store, "reserve", side_effect=AssertionError("remote write")):
            with self.assertRaisesRegex(ValidationError, "academic_reservation_local_only"):
                reserve_frozen_local(store, {}, [], expected_head=GENESIS)

    def test_rejects_invalid_plan_without_changing_genesis(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/"journal.git"
            root.mkdir()
            store = _fixture_store(root)
            self.assertEqual(store.read(), (store.genesis, initial_state()))
            plan = dict(activation_id="fixture", approval_ref="fixture", rights_ref="fixture",
                        revision="a"*64, expires_at="2099-01-01T00:00:00+00:00")
            with self.assertRaisesRegex(ValidationError, "academic_request_set"):
                reserve_frozen_local(store, plan, [], expected_head=store.genesis)
            self.assertEqual(store.read(), (store.genesis, initial_state()))

    def test_claim_rejects_remote_before_io(self):
        from auditor.tests.rehearsal import claim_frozen_local
        store=pilot_store()
        with patch.object(store,"_load",side_effect=AssertionError("remote read")):
            with self.assertRaisesRegex(ValidationError,"academic_claim_local_only"):
                claim_frozen_local(store,plan={},prepared=[],config=b"",env={},
                    raw_event={},head="a"*64,parents=[],message="",changes=[])

    def test_publication_rejects_remote(self):
        with self.assertRaisesRegex(ValidationError,"academic_publication_local_only"):
            AcademicFixtureStore(remote=REMOTE,genesis=GENESIS)


class TestClaimReadbackIntegration(unittest.TestCase):
    def setUp(self):
        self.fixture = JournalFixture(self.addCleanup)

    def args(self):
        a = self.fixture.setup_reservation()
        before = self.fixture.store.read()
        binding = validate_mock_gate(a["plan"], a["prepared"], before, a["reservation_commit"],
                                     a["activation_sha"], a["event"])
        claim = self.fixture.store.claim(**a)
        return dict(before=before, after=self.fixture.store.read(), binding=binding,
                    nonce=claim["claim_nonce"], experiment=MOCK_EXPERIMENT, identity=IDENTITY), claim

    def test_verifies_exact_durable_claim(self):
        args, claim = self.args()
        result = verify_claim_readback(**args)
        self.assertEqual(result["claim_commit"], claim["claim_commit"])
        self.assertEqual(result["state_sha256"], digest(encode(args["after"][1])))
        self.assertIs(result["execution_authorized"], False)

    def test_rejects_wrong_runner_reservation_and_missing_claim(self):
        args, _ = self.args()
        for changes in (dict(binding=dict(args["binding"], run_id="124")),
                        dict(binding=dict(args["binding"], reservation_commit="d"*64)),
                        dict(nonce="f"*64),
                        dict(observed_required=True)):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                verify_claim_readback(**{**args, **changes})
        head, state = args["after"]
        invalid = copy.deepcopy(state)
        del invalid["batches"][0]["claim"]
        with self.assertRaises(ValidationError):
            verify_claim_readback(**{**args, "after": (head, invalid)})
        with self.assertRaisesRegex(ValidationError, "academic_claim_expired"):
            verify_claim_readback(**{**args, "now": "2099-01-01T00:00:00+00:00"})


class TestValidatorCohortIntegration(unittest.TestCase):
    def test_supports_multiple_models_in_shared_provider_cohort(self):
        ps=[prepare_synthetic(n) for n in pilot_validators()]
        self.assertEqual([p.validator.model.name for p in ps],["fixture/validator-a","fixture/validator-b","fixture/validator-c"])
        self.assertEqual(len({p.identity["request_sha256"] for p in ps}),3)
        self.assertEqual(len({p.payload_sha256 for p in ps}),1)
        self.assertEqual(ps[0].validator,pilot_validators()["validator-a"])
        for p in ps:
            b=json.loads(p.body)
            self.assertEqual(b["response_format"],protocol()[0]["response_format"])
            self.assertEqual(b["messages"],json.loads(ps[0].body)["messages"])
            self.assertEqual(b["reasoning_effort"],"low")
            self.assertEqual(b["max_completion_tokens"],500)
            self.assertEqual(p.validator.provider.credential_ref,"FIXTURE_API_KEY")
            validate_identity(p.identity)
            self.assertEqual(_curl_once(p,"fixture-only",run=CurlFixture(p)),encode(envelope(p)))
        r=compare(ps,[normalize(p,encode(envelope(p))) for p in ps])
        self.assertTrue(r["relation_agreement"])
        self.assertIsNone(r["accepted_relation"])
        with self.assertRaisesRegex(ValidationError,"validator_set"):
            compare([*ps[:2],ps[0]],[])


class TestFullIntegration(unittest.TestCase):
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


class TestMockLifecycle(unittest.TestCase):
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
