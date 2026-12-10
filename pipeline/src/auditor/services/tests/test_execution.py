from datetime import datetime, timedelta, timezone
from pathlib import Path
import copy
import tempfile
import unittest

from auditor.protocols.wa_va_multi_agent_v1 import legacy_validators, prepare_synthetic
from auditor.models.contracts import ValidationError
from auditor.models.integrity import encode
from auditor.services.planning import make_plan, candidate_plan
from auditor.models.reservation import initial
from auditor.services.planning import reserve_batch
from auditor.tests.support.deployment import activation_message, validate_gate, REPOSITORY, BRANCH, ACTOR
from auditor.tests.support.execution import simulate_batch
from auditor.tests.support.responses import envelope

class ExecutionGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p=[prepare_synthetic(n) for n in legacy_validators()]
        self.plan=make_plan(activation_id="fixture",approval_ref="mock",
            revision="a"*64,expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=self.p,reservations={p.identity["request_sha256"]:10000 for p in self.p},
            provider_budgets={"groq":{"requests":1,"tokens":10000},
                              "openrouter":{"requests":2,"tokens":20000}},rights_ref="mock")
        self.sha="b"*64
        self.reservation="c"*64
        self.state=reserve_batch(initial(),self.plan,self.p)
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
        self.assertEqual(calls,list(legacy_validators()))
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
                        dict(journal_snapshot=(self.reservation,initial())),
                        dict(plan=dict(self.plan,approval_ref="other")),
                        dict(prepared=self.p[:-1])]:
            with self.assertRaises(ValidationError):
                validate_gate(**dict(self.args,**changes))
        bad=copy.deepcopy(self.state)
        bad["batches"][0]["attempts"][0]["reserved_tokens"]+=1
        with self.assertRaisesRegex(ValidationError,"gate_reservation_binding"):
            validate_gate(**dict(self.args,journal_snapshot=(self.reservation,bad)))
    def test_expired_gate(self):
        with self.assertRaisesRegex(ValidationError,"gate_expiry"):
            validate_gate(**self.args,now="2099-01-01T00:00:00+00:00")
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
        p = prepare_synthetic("groq_qwen")
        kwargs = dict(activation_id="offline-fixture", approval_ref="fixture",
                      rights_ref="fixture", revision="a"*64,
                      expires_at="2099-01-01T00:00:00+00:00")
        with self.assertRaisesRegex(ValidationError, "academic_request_set"):
            candidate_plan([p], **kwargs)
        with self.assertRaisesRegex(ValidationError, "academic_request_binding"):
            candidate_plan([p]*8, **kwargs)
