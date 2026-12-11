from datetime import datetime, timedelta, timezone
from pathlib import Path
import copy
import tempfile
import unittest
from dataclasses import replace
from types import SimpleNamespace

from auditor.tests.fixtures import pilot_validators, prepare_synthetic
from auditor.models.integrity import ValidationError
from auditor.models.integrity import encode
from auditor.tests.fixtures import build_plan, experiment_plan
from auditor.models.journal import initial_state
from auditor.tests.fixtures import reserve_batch
from auditor.tests.fixtures import activation_message, validate_mock_gate, REPOSITORY, BRANCH, ACTOR
from auditor.tests.rehearsal import simulate_batch
from auditor.tests.fixtures import envelope, EXPERIMENT
from auditor.services.execution import _execute_batch
from auditor.tests.fixtures import RUNTIME

class ExecutionGateTests(unittest.TestCase):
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
    def test_valid_binding_and_mock_receipts(self):
        calls=[]
        def mock(p):
            calls.append(p.validator.id)
            return encode(envelope(p))
        r=self.simulate(mock)
        self.assertEqual(calls,list(pilot_validators()))
        self.assertEqual(r["mode"],"offline_mock")
        self.assertEqual(r["canonical_changes"],0)
        self.assertEqual(r["binding"]["reservation_commit"],self.reservation)
        self.assertTrue(all(x["status"]=="provisional" for x in r["records"]))
        self.assertTrue(all(x["status"]=="finished" for x in r["ledger"]))
        with self.assertRaises(FileExistsError):
            self.simulate(mock)
        self.assertEqual(len(calls),3)
    def test_event_mismatch_never_invokes_transport(self):
        def forbidden(p):
            self.fail("unexpected transport")
        for k,v in [("actor","other"),("ref","refs/heads/dev"),("event_name","pull_request"),
                    ("run_attempt",2),("before","d"*64),("after","d"*64),
                    ("message","different"),("run_id","0"),("repository","other/repo")]:
            with self.assertRaises(ValidationError):
                self.simulate(forbidden,event=dict(self.event,**{k:v}))
            self.assertFalse(self.path.exists())
    def test_unreserved_or_tampered_plan_rejected(self):
        for changes in [dict(journal_snapshot=("d"*64,self.state)),
                        dict(journal_snapshot=(self.reservation,initial_state())),
                        dict(plan=dict(self.plan,approval_ref="other")),
                        dict(prepared=self.p[:-1])]:
            with self.assertRaises(ValidationError):
                validate_mock_gate(**dict(self.args,**changes))
        bad=copy.deepcopy(self.state)
        bad["batches"][0]["attempts"][0]["reserved_tokens"]+=1
        with self.assertRaisesRegex(ValidationError,"gate_reservation_binding"):
            validate_mock_gate(**dict(self.args,journal_snapshot=(self.reservation,bad)))
    def test_expired_gate(self):
        with self.assertRaisesRegex(ValidationError,"gate_expiry"):
            validate_mock_gate(**self.args,now="2099-01-01T00:00:00+00:00")
    def test_unknown_outcome_stops_entire_batch(self):
        calls=[]
        def unknown(p):
            calls.append(p.validator.id)
            raise TimeoutError("not logged")
        r=self.simulate(unknown)
        self.assertEqual(len(calls),1)
        self.assertEqual([x["status"] for x in r["records"]],
                         ["transport_unknown_outcome","not_run","not_run"])
        self.assertEqual(sum(x["status"]=="unknown" for x in r["ledger"]),1)
    def test_invalid_response_stops_entire_batch(self):
        calls=[]
        def invalid(p):
            calls.append(p.validator.id)
            return b"not-json"
        r=self.simulate(invalid)
        self.assertEqual(len(calls),1)
        self.assertEqual([x["status"] for x in r["records"]],
                         ["invalid_response","not_run","not_run"])
    def test_usage_overrun_stops_entire_batch(self):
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


class AcademicPlanTests(unittest.TestCase):
    def test_missing_or_synthetic_requests_rejected(self):
        p = prepare_synthetic("validator-b")
        kwargs = dict(activation_id="offline-fixture", approval_ref="fixture",
                      rights_ref="fixture", revision="a"*64,
                      expires_at="2099-01-01T00:00:00+00:00")
        with self.assertRaisesRegex(ValidationError, "academic_request_set"):
            experiment_plan([p], **kwargs)
        with self.assertRaisesRegex(ValidationError, "academic_request_binding"):
            experiment_plan([p]*12, **kwargs)


class BatchExecutorTests(unittest.TestCase):
    """Use the production executor with explicitly synthetic inputs and timing."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.prepared = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.validators()]
        self.reservations = {p.identity["request_sha256"]: 8000 for p in self.prepared}
        n = len(self.prepared)
        policy = replace(EXPERIMENT.profile.policy, max_requests=n,
                         reserved_tokens=sum(self.reservations.values()))
        # Only the historical source identity lookup is replaced. Planning,
        # request accounting, timing, normalization and stop logic are real.
        self.experiment = SimpleNamespace(
            profile=SimpleNamespace(policy=policy, scope=EXPERIMENT.profile.scope),
            validators=EXPERIMENT.validators,
            reservations=lambda _: dict(self.reservations),
            normalize=EXPERIMENT.normalize)
        self.plan = build_plan(activation_id="batch-unit-test", approval_ref="fixture",
            rights_ref="fixture", revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=self.prepared, reservations=self.reservations,
            provider_budgets={policy.provider_id: {"requests": n, "tokens": policy.reserved_tokens}})
        from auditor.models.integrity import digest
        self.binding = {"plan_sha256": digest(encode(self.plan))}
        self.clock = 0.0
        self.calls = []
        self.waits = []

    def execute(self, *, fault=None):
        def post(p):
            self.calls.append(p.identity["request_sha256"])
            self.clock += 2
            if fault == "unknown":
                raise TimeoutError("synthetic")
            response = envelope(p)
            if fault == "overrun":
                response["usage"].update(prompt_tokens=8001, total_tokens=8021)
            return b"not-json" if fault == "invalid" else encode(response)

        def sleep(seconds):
            self.waits.append(seconds)
            self.clock += seconds-1 if fault == "short_wait" else seconds

        return _execute_batch(self.plan, self.prepared, self.binding,
            Path(self.tmp.name)/"batch.sqlite3", experiment=self.experiment,
            post=post, clock=lambda: self.clock, sleep=sleep, transport=RUNTIME.transport)

    def test_real_batch_orders_and_spaces_requests(self):
        result = self.execute()
        self.assertEqual(self.calls, [a["identity"]["request_sha256"] for a in self.plan["attempts"]])
        self.assertEqual(self.waits, [self.experiment.profile.policy.spacing_seconds]*2)
        self.assertEqual([r["status"] for r in result["records"]], ["provisional"]*3)
        self.assertEqual(result["mode"], "academic_offline_rehearsal")
        with self.assertRaises(FileExistsError):
            self.execute()
        self.assertEqual(len(self.calls), 3)

    def test_real_batch_stops_on_short_wait(self):
        result = self.execute(fault="short_wait")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.waits, [self.experiment.profile.policy.spacing_seconds])
        self.assertEqual([r["status"] for r in result["records"]], ["provisional", "not_run", "not_run"])

    def test_real_batch_stops_on_unknown_invalid_or_overrun(self):
        for fault, status in (("unknown", "transport_unknown_outcome"),
                              ("invalid", "invalid_response"), ("overrun", "provisional")):
            with self.subTest(fault=fault):
                self.calls.clear()
                self.waits.clear()
                self.clock = 0
                (Path(self.tmp.name)/"batch.sqlite3").unlink(missing_ok=True)
                result = self.execute(fault=fault)
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(self.waits, [])
                self.assertEqual([r["status"] for r in result["records"]], [status, "not_run", "not_run"])
                self.assertEqual(result["canonical_changes"], 0)
