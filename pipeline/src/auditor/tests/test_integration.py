from dataclasses import replace
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from pathlib import Path
import unittest


from auditor.models.integrity import ValidationError
from auditor.models.integrity import encode

from auditor.tests.fixtures import post_synthetic
from auditor.tests.fixtures import CurlFixture
from auditor.storage.ledger import AttemptLedger
import tempfile
from auditor.tests.fixtures import envelope
from auditor.models.integrity import digest
import copy
from auditor.models.journal import initial_state


from auditor.tests.fixtures import REPOSITORY
from auditor.tests.fixtures import BRANCH
from auditor.tests.fixtures import ACTOR
from auditor.tests.rehearsal import simulate_batch
from unittest.mock import patch
from auditor.tests.rehearsal import reserve_frozen_local
from auditor.tests.fixtures import init_local_journal
from auditor.tests.fixtures import GENESIS
from auditor.tests.fixtures import REMOTE
from auditor.tests.rehearsal import RehearsalJournal
from auditor.tests.fixtures import local_journal
from auditor.tests.fixtures import reviewed_journal
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from auditor.models.integrity import utc
from auditor.tests.fixtures import JournalFixture
import json


from auditor.tests.rehearsal import simulate_full_batch
from threading import Lock
from auditor.tests.rehearsal import run_local_mock
from auditor.services.authorization import verify_claim_readback
from auditor.tests.fixtures import MOCK_EXPERIMENT, IDENTITY


from auditor.tests.fixtures import EXPERIMENT
from auditor.services import planning
from auditor.services import authorization

class TestMockTransport(unittest.TestCase):
    def setUp(self):
        self.ps = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.validators()]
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
                post_synthetic(changed,self.key,run=f)
        self.assertEqual(f.calls,[])


class TestPlanLedgerIntegration(unittest.TestCase):
    def setUp(self):
        self.ps = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.validators()]
        self.key = "fixture-not-a-real-key"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def plan(self, ps, caps=None, *, tokens=10000):
        totals = {}
        for p in ps:
            c = totals.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            c["requests"] += 1
            c["tokens"] += tokens
        return planning.build_plan(activation_id="transport-fixture", approval_ref="fixture",
            rights_ref="fixture", revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=ps, reservations={p.identity["request_sha256"]:tokens for p in ps},
            provider_budgets=totals if caps is None else caps, experiment=EXPERIMENT)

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
        self.p=[EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.validators()]
        self.plan=planning.build_plan(activation_id="fixture",approval_ref="mock",
            revision="a"*64,expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=self.p,reservations={p.identity["request_sha256"]:10000 for p in self.p},
            provider_budgets={"fixture-provider":{"requests":3,"tokens":30000}},rights_ref="mock", experiment=EXPERIMENT)
        self.sha="b"*64
        self.reservation="c"*64
        self.state=planning.reserve_batch(initial_state(),self.plan,self.p, experiment=MOCK_EXPERIMENT)
        self.event=dict(repository=REPOSITORY,ref=BRANCH,actor=ACTOR,event_name="push",
            run_attempt=1,before=self.plan["revision"],after=self.sha,run_id="123",
            message=authorization.activation_message(self.plan,self.reservation))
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
        self.assertEqual(calls,list(EXPERIMENT.validators()))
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
        store = reviewed_journal()
        with patch.object(store, "reserve", side_effect=AssertionError("remote write")):
            with self.assertRaisesRegex(ValidationError, "academic_reservation_local_only"):
                reserve_frozen_local(store, {}, [], expected_head=GENESIS)

    def test_rejects_invalid_plan_without_changing_genesis(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/"journal.git"
            root.mkdir()
            store = init_local_journal(root)
            self.assertEqual(store.read(), (store.genesis, initial_state()))
            plan = dict(activation_id="fixture", approval_ref="fixture", rights_ref="fixture",
                        revision="a"*64, expires_at="2099-01-01T00:00:00+00:00")
            with self.assertRaisesRegex(ValidationError, "academic_request_set"):
                reserve_frozen_local(store, plan, [], expected_head=store.genesis)
            self.assertEqual(store.read(), (store.genesis, initial_state()))

    def test_claim_rejects_remote_before_io(self):
        from auditor.tests.rehearsal import claim_frozen_local
        store=reviewed_journal()
        with patch.object(store,"_load",side_effect=AssertionError("remote read")):
            with self.assertRaisesRegex(ValidationError,"academic_claim_local_only"):
                claim_frozen_local(store,plan={},prepared=[],config=b"",env={},
                    raw_event={},head="a"*64,parents=[],message="",changes=[])

    def test_publication_rejects_remote(self):
        with self.assertRaisesRegex(ValidationError,"academic_publication_local_only"):
            RehearsalJournal(remote=REMOTE,genesis=GENESIS)


class TestClaimReadbackIntegration(unittest.TestCase):
    def setUp(self):
        self.fixture = JournalFixture(self.addCleanup)

    def args(self):
        a = self.fixture.setup_reservation()
        before = self.fixture.store.read()
        binding = authorization.validate_mock_gate(a["plan"], a["prepared"], before, a["reservation_commit"],
                                     a["activation_sha"], a["event"], experiment=MOCK_EXPERIMENT, identity=IDENTITY)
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
        ps=[EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.validators()]
        self.assertEqual([p.validator.model.name for p in ps],["fixture/validator-a","fixture/validator-b","fixture/validator-c"])
        self.assertEqual(len({p.identity["request_sha256"] for p in ps}),3)
        self.assertEqual(len({p.payload_sha256 for p in ps}),1)
        self.assertEqual(ps[0].validator,EXPERIMENT.validators()["validator-a"])
        for p in ps:
            b=json.loads(p.body)
            self.assertEqual(b["response_format"],EXPERIMENT.protocol()[0]["response_format"])
            self.assertEqual(b["messages"],json.loads(ps[0].body)["messages"])
            self.assertEqual(b["reasoning_effort"],"low")
            self.assertEqual(b["max_completion_tokens"],500)
            self.assertEqual(p.validator.provider.credential_ref,"FIXTURE_API_KEY")
            planning.validate_identity(p.identity, experiment=MOCK_EXPERIMENT)
            self.assertEqual(post_synthetic(p,"fixture-only",run=CurlFixture(p)),encode(envelope(p)))
        r=EXPERIMENT.compare(ps,[EXPERIMENT.normalize(p,encode(envelope(p))) for p in ps])
        self.assertTrue(r["relation_agreement"])
        self.assertIsNone(r["accepted_relation"])
        with self.assertRaisesRegex(ValidationError,"validator_set"):
            EXPERIMENT.compare([*ps[:2],ps[0]],[])


class TestFullIntegration(unittest.TestCase):
    def setUp(self):
        self.fixture = JournalFixture(self.addCleanup)

    def args(self):
        ps=[EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.validators()]
        caps={"fixture-provider":{"requests":3,"tokens":24000}}
        plan=planning.build_plan(activation_id="full-fixture",approval_ref="fixture",
            rights_ref="fixture",revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=ps,reservations={p.identity["request_sha256"]:
                8000 for p in ps},
            provider_budgets=caps, experiment=EXPERIMENT)
        r=self.fixture.store.reserve(plan,ps,expected_head=self.fixture.genesis,publication_approved=True)
        head=r["reservation_commit"]
        event=dict(repository=REPOSITORY,ref=BRANCH,actor=ACTOR,event_name="push",
            run_attempt=1,before=plan["revision"],after="b"*64,run_id="123",
            message=authorization.activation_message(plan,head))
        return dict(store=self.fixture.store,plan=plan,prepared=ps,reservation_commit=head,
            activation_sha="b"*64,event=event,ledger_path=Path(self.fixture.tmp.name)/"full.sqlite3")

    def test_three_models_complete_and_replay_rejected(self):
        a=self.args()
        r=simulate_full_batch(**a)
        self.assertEqual(r["fixture_calls"],list(EXPERIMENT.validators()))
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
            simulate_full_batch(**{**a,"store":reviewed_journal()})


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
        other=local_journal(remote=self.fixture.remote,genesis=self.fixture.genesis)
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
            other=local_journal(remote=self.fixture.remote,genesis=self.fixture.genesis)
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
        other=local_journal(remote=self.fixture.remote,genesis=self.fixture.genesis)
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
            self.invoke(a,store=reviewed_journal())
        self.assertEqual(self.fixture.store.read()[0],a["reservation_commit"])


class TestOwnerRunnerIntegration(unittest.TestCase):
    """The actual live-shaped path, confined to a disposable synthetic profile.

    Only the external readers, Git destination and clock are substituted.
    No production validator, owner/runner service or journal transition is
    patched. No fixture output is retained as scientific/provider evidence.
    """
    def setUp(self):
        from contextlib import ExitStack
        from dataclasses import asdict
        from auditor.models.context import ExecutionTrust, ExecutionContext
        from auditor.models.infrastructure import JournalConfiguration
        from auditor.manifests import load_infrastructure
        from auditor.storage.journal import GitJournal
        from auditor.services.owner import OwnerService, compose_journal, journal_checks
        from auditor.tests.profile_fixture import ProfileFixture
        from auditor.tests.fixtures import workflow_records
        import os
        import subprocess

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.profile = ProfileFixture(self.root, task_count=1)
        self.experiment = self.profile.experiment
        self.identity = IDENTITY
        self.revision, self.activation = "a"*64, "b"*64
        self.remote = "https://github.com/" + self.identity.repository + ".git"
        self.ref = "refs/heads/isolated-owner-runner"
        self.local = self.root / "isolated.git"
        self.local.mkdir()
        self.elapsed = 0.0
        self.epoch = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.calls, self.keys, self.waits, self.lines = [], [], [], []
        self.ready = None
        self.fault = None
        self.approval = {"schema": "owner-approval", "version": 2,
            "profile_blob": self.experiment.profile.profile_blob,
            "activation_id": "test-run", "revision": self.revision,
            "approved_at": self.epoch.isoformat(),
            "expires_at": (self.epoch + timedelta(hours=1)).isoformat(),
            "owner": self.identity.actor, "rights_ref": "test-rights",
            "account_ref": "test-account", "environment_ref": "test-env",
            "paid_budget": 0, "requests": self.experiment.profile.policy.max_requests,
            "reserved_tokens": self.experiment.profile.policy.reserved_tokens,
            "minute_tokens": self.experiment.profile.policy.minute_tokens,
            "daily_tokens_available": self.experiment.profile.policy.reserved_tokens,
            "daily_requests_available": self.experiment.profile.policy.max_requests,
            "exclusive_account_window": True, "public_subset_only": True,
            "publish_normalized_results": True}

        stack = ExitStack()
        self.addCleanup(stack.close)
        real_run = subprocess.run
        # Keep actual bounded git subprocesses, but enforce file-only transport
        # and a clean configuration. Any other remote/command is a test failure.
        git_env = {"PATH": os.environ["PATH"], "HOME": str(self.root),
                   "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                   "GIT_ALLOW_PROTOCOL": "file", "GIT_TERMINAL_PROMPT": "0",
                   "GIT_CONFIG_COUNT": "0", "LC_ALL": "C"}
        def local_git(args, **kw):
            self.assertEqual(args[0:2], ["git", "-C"])
            self.assertNotIn("env", kw)
            args = [str(x) for x in args]
            args = [str(self.local) if x == self.remote else x for x in args]
            self.assertFalse(any("://" in x or x.startswith("git@") for x in args))
            return real_run(args, **kw, env=git_env)
        stack.enter_context(patch("auditor.storage.journal.subprocess.run", side_effect=local_git))

        # Deterministic wall clock AND monotonic clock, including SQLite
        # reserve/finish timestamps, so the real live spacing checks run.
        test = self
        class WallClock(datetime):
            @classmethod
            def now(cls, tz=None):
                value = test.epoch + timedelta(seconds=test.elapsed)
                return value.astimezone(tz) if tz else value.replace(tzinfo=None)
        for module in ("auditor.models.journal", "auditor.storage.ledger",
                       "auditor.services.authorization", "auditor.services.execution",
                       "auditor.services.runner", "auditor.services.publication"):
            stack.enter_context(patch(module + ".datetime", WallClock))

        checks = journal_checks(self.experiment, self.identity)
        def factory(*, remote, genesis):
            return GitJournal(checks=checks, configuration=JournalConfiguration(
                remote, self.ref, genesis, 45, profile_blob=self.experiment.profile.profile_blob))
        seed = init_local_journal(self.local, factory=factory)
        infra = self.root / "infrastructure.json"
        raw = encode({"schema": "experiment-infrastructure", "version": 2,
            "profile_blob": self.experiment.profile.profile_blob,
            "workflow": asdict(self.identity),
            "runtime": {"claim_wait_seconds": 150, "claim_poll_seconds": 3,
                "checkout_git_timeout_seconds": 30,
                "transport": {"connect_timeout_seconds": 10, "request_timeout_seconds": 60}},
            "journal": {"remote": self.remote, "ref": self.ref,
                "genesis": seed.genesis, "git_timeout_seconds": 45}})
        infra.write_bytes(raw)
        trust = ExecutionTrust(infra, digest(raw), self.experiment.profile.profile_blob,
                               self.experiment.profile.validators[0].provider.credential_ref)
        identity, config, runtime = load_infrastructure(trust)
        self.context = ExecutionContext(identity, config, self.revision, trust, runtime)
        self.store = compose_journal(configuration=config, experiment=self.experiment, context=self.context)
        self.owner = OwnerService(self.store, experiment=self.experiment, context=self.context)
        self.plan, receipt = self.owner.reserve(self.approval, expected_head=seed.genesis,
                                                publication_approved=True)
        self.reservation = receipt["reservation_commit"]
        self.before = self.store.read()
        self.config = authorization.live_activation(self.approval, self.reservation,
            identity=self.identity, experiment=self.experiment)
        self.message = authorization.activation_message(self.plan, self.reservation)
        self.env = dict(GITHUB_ACTIONS="true", RUNNER_ENVIRONMENT="github-hosted",
            GITHUB_REPOSITORY=identity.repository, GITHUB_REF=identity.ref,
            GITHUB_EVENT_NAME="push", GITHUB_ACTOR=identity.actor,
            GITHUB_TRIGGERING_ACTOR=identity.actor, GITHUB_RUN_ATTEMPT="1",
            GITHUB_WORKFLOW_REF=identity.workflow, GITHUB_WORKFLOW_SHA=self.activation,
            GITHUB_SHA=self.activation, GITHUB_RUN_ID="123", GITHUB_JOB=identity.job_key,
            GITHUB_EVENT_PATH=str(self.root / "event.json"), RUNNER_TEMP=str(self.root))
        self.raw_event = dict(ref=identity.ref, repository={"full_name":identity.repository},
            sender={"login":identity.actor}, created=False, deleted=False, forced=False,
            before=self.revision, after=self.activation,
            head_commit={"id":self.activation, "message":self.message})
        self.event = dict(repository=identity.repository, ref=identity.ref, actor=identity.actor,
            event_name="push", run_attempt=1, before=self.revision, after=self.activation,
            run_id="123", message=self.message)
        self.run_record, self.job_record = workflow_records(identity, self.activation)
        self.final_run, self.final_job = workflow_records(identity, self.activation, completed=True)
        _, self.prepared = self.experiment.reconstruct(self.profile.source_stream, self.profile.verify_node)

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.elapsed += seconds

    def emit(self, line):
        if line.startswith("AUDITOR-CLAIM-READY "):
            self.assertIsNone(self.ready)
            self.ready = json.loads(line.split(" ", 1)[1])
            claim = self.owner.claim(self.plan, expected_head=self.reservation,
                event=self.event, activation_sha=self.activation, run=self.run_record,
                job=self.job_record, publication_approved=True)
            self.assertEqual({k: claim[k] for k in self.ready}, self.ready)
        else:
            self.assertTrue(line.startswith("AUDITOR-LIVE-RECEIPT "))
            self.lines.append(line)

    def read_key(self):
        batch = self.store.read()[1]["batches"][-1]
        self.assertIn("observation", batch["claim"])
        self.assertEqual(batch["claim"]["run_id"], "123")
        self.keys.append(True)
        return b"test-only-not-a-real-key"

    def transport(self, args, **kw):
        from types import SimpleNamespace
        if "--version" in args:
            return SimpleNamespace(returncode=0, stdout=b"curl 8.4.0")
        self.assertEqual(len(self.keys), 1)
        raw = Path(args[args.index("--data-binary")+1][1:]).read_bytes()
        matches = [p for p in self.prepared if p.body == raw
                   and p.validator.provider.endpoint == args[-1]]
        self.assertEqual(len(matches), 1)
        p = matches[0]
        self.calls.append(p.identity["request_sha256"])
        self.elapsed += 2
        if self.fault == "unavailable":
            return CurlFixture(p, status=b"429", body=b"")(args, **kw)
        # Live-shaped unit test records exist only in the disposable profile.
        # The real-profile rehearsal still uses its explicitly rejected marker.
        decision = {"relation": "equivalent", "grade_comparison": "same_or_overlapping",
            "rationale": "Unit test data only.", "left_components": ["test"],
            "right_components": ["test"], "evidence_ids": list(p.primary_ids)}
        return CurlFixture(p, body=encode(envelope(p, decision)))(args, **kw)

    def run_job(self, **changes):
        from auditor.services.runner import run
        args = dict(context=self.context, experiment=self.experiment,
            source_stream=self.profile.source_stream, verify_node=self.profile.verify_node,
            env=self.env, read_checkout=lambda: {"head": self.activation,
                "parents": [self.revision], "message": self.message,
                "changes": ["A\t"+self.identity.activation_path]},
            read_activation=lambda _: self.config, read_event=lambda _: self.raw_event,
            read_key=self.read_key, emit=self.emit, transport_run=self.transport,
            clock=lambda: self.elapsed, sleep=self.sleep)
        run(**{**args, **changes})

    def finalize(self, **changes):
        def read_logs(repository, job_id):
            self.assertEqual((repository, job_id), (self.identity.repository, "456"))
            return "\n".join(self.lines)
        args = dict(expected_head=self.store.read()[0], run=self.final_run,
            job=self.final_job, read_job_logs=read_logs, publication_approved=True)
        return self.owner.finalize(**{**args, **changes})

    def test_owner_runner_publish_and_replay_rejection(self):
        self.run_job()
        count = self.experiment.profile.policy.max_requests
        self.assertEqual(self.calls, [a["identity"]["request_sha256"] for a in self.plan["attempts"]])
        self.assertEqual(self.waits, [self.experiment.profile.policy.spacing_seconds]*(count-1))
        self.assertEqual(len(self.keys), 1)
        claim = self.store.read()
        # The authenticated job identity must survive all the way to publication.
        wrong = dict(self.final_job, id=457, url=self.final_job["url"].replace("/456", "/457"))
        with self.assertRaisesRegex(ValidationError, "controller_observed_job_changed"):
            self.finalize(job=wrong)
        self.assertEqual(self.store.read(), claim)
        receipt = self.finalize()
        self.assertEqual(receipt["totals"]["provisional"], count)
        persisted = self.store.read_result(receipt["bundle_sha256"])
        self.assertEqual(persisted["canonical_changes"], 0)
        self.assertEqual(persisted["origin"]["job_id"], "456")
        self.assertEqual(self.store.read()[0], receipt["result_commit"])
        with self.assertRaises(ValidationError):
            self.run_job()
        self.assertEqual(len(self.keys), 1)
        self.assertEqual(len(self.calls), count)
        with self.assertRaises(ValidationError):
            self.finalize()

    def test_invalid_activation_rejected_before_claim_or_key(self):
        with self.assertRaisesRegex(ValidationError, "runtime_context"):
            self.run_job(env=dict(self.env, GITHUB_RUN_ATTEMPT="2"))
        self.assertEqual(self.store.read(), self.before)
        self.assertIsNone(self.ready)
        self.assertEqual((self.keys, self.calls, self.lines), ([], [], []))

    def test_unknown_usage_stops_tail_and_publishes_only_metadata(self):
        self.fault = "unavailable"
        self.run_job()
        receipt = self.finalize()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(receipt["totals"]["usage_unknown"], 1)
        self.assertEqual(receipt["totals"]["not_run"], self.experiment.profile.policy.max_requests-1)
        self.assertEqual(receipt["totals"]["provisional"], 0)


class TestProfileRehearsalIntegration(unittest.TestCase):
    def test_current_synthetic_profile_keeps_offline_results_isolated(self):
        from auditor.tests.profile_fixture import ProfileFixture
        from auditor.tests.fixtures import DEPLOYMENT
        from auditor.tests.rehearsal import verify_profile_rehearsal
        with tempfile.TemporaryDirectory() as directory:
            fixture = ProfileFixture(Path(directory), task_count=1)
            _, prepared = fixture.experiment.reconstruct(fixture.source_stream, fixture.verify_node)
            report = verify_profile_rehearsal(fixture.experiment, prepared, deployment=DEPLOYMENT)
            self.assertTrue(report["ordinary_store_rejected_fixture"])
            self.assertTrue(report["claim_replay_rejected"])
            self.assertTrue(report["publication_replay_rejected"])
            self.assertTrue(report["cross_activation_replay_rejected"])
            self.assertEqual(report["invalid_activations_rejected"], 5)
            self.assertEqual(report["provider_calls"], 0)
            self.assertEqual(report["production_journal_writes"], 0)
            self.assertIs(report["execution_authorized"], False)
            self.assertEqual(set(report["transport_rehearsal"]["scenarios"]),
                             {"success", "unavailable", "unknown", "invalid_response", "overrun", "short_wait"})
