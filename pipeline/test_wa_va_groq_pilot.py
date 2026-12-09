import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from git_checkpoint import git, CheckpointError
from llm_providers import GroqProvider, ProviderError
from test_wa_va_groq_preflight import fixture
from wa_va_groq_pilot import prepare, execute, authorize, PilotCheckpoint, RIGHTS_FILE

class PilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.remote=self.root/"remote.git"
        self.remote.mkdir()
        git(self.remote,"init","--bare","--object-format=sha256")
        self.review=json.loads(RIGHTS_FILE.read_text())
        self.tasks,self.verified,self.prior=fixture()
        for d in self.prior["decisions"]:
            d.update(proposed_relation="equivalent",grade_comparison="same_or_overlapping")
        self.provider=GroqProvider()
        self.prepared=prepare(self.tasks,self.verified,self.review,self.prior,self.provider)
        self.i=0
    def tearDown(self):
        self.tmp.cleanup()
    def call(self,**kw):
        self.i+=1
        return execute(self.root/str(self.i),str(self.remote),self.prepared,self.prior,
                       self.provider,sleep=lambda _:None,**kw)
    def response(self,body,key):
        payload=json.loads(body["messages"][1]["content"])
        return {"relation":"equivalent","grade_comparison":"same_or_overlapping",
                "rationale":"The two tasks require the same mathematical operation.",
                "wa_components":["area"],"va_components":["area"],
                "evidence_ids":[s["requirement"]["id"] for s in payload.values()]},{
                "input_tokens":500,"output_tokens":200,"total_tokens":700,"elapsed_ms":1,
                "quota_headers":{"x-ratelimit-remaining-requests":50,
                                 "x-ratelimit-remaining-tokens":8000}}
    def test_authorization_gate(self):
        self.review["groq"]["account_zdr"]="not_verified"
        with self.assertRaisesRegex(ValueError,"bounded_rights_gate_closed"):
            authorize(self.review)
    def test_complete_and_restore(self):
        base=datetime(2026,12,9,12,tzinfo=timezone.utc)
        ticks=iter(base+timedelta(seconds=70*i) for i in range(40))
        with patch("wa_va_groq_pilot.now",side_effect=lambda:next(ticks)), \
             patch.object(self.provider,"complete",side_effect=self.response) as m:
            first=self.call(key="fake",initialize=True)
            second=self.call(verify_only=True)
            self.assertEqual(m.call_count,4)
        self.assertEqual((first["completed"],first["relation_agreements"],first["total_tokens"]),(4,4,2800))
        self.assertEqual(second["provider_calls_this_run"],0)
        cp=PilotCheckpoint(self.root/"inspect",str(self.remote),self.prepared)
        try:
            for r in cp.journal.snapshot()["attempts"]:
                self.assertTrue(r["result"]["attribution"])
                self.assertIn("change_notice",r["result"])
                self.assertNotIn("Calculate the area of a square.",json.dumps(r))
        finally:
            cp.close()
    def test_precommit_failure(self):
        with patch.object(PilotCheckpoint,"publish",side_effect=CheckpointError("failure")), \
             patch.object(self.provider,"complete") as m:
            with self.assertRaises(CheckpointError):
                self.call(key="fake",initialize=True)
            m.assert_not_called()
    def test_unknown_blocks_restart(self):
        with patch.object(self.provider,"complete",side_effect=ProviderError("transport_unknown_outcome")) as m:
            first=self.call(key="fake",initialize=True)
            second=self.call(key="fake")
            self.assertEqual(m.call_count,1)
        self.assertEqual((first["status"],second["status"]),("paused_unresolved","paused_unresolved"))
    def test_missing_headers_stop(self):
        def missing(body,key):
            d,m=self.response(body,key)
            m.pop("quota_headers")
            return d,m
        with patch.object(self.provider,"complete",side_effect=missing) as m:
            first=self.call(key="fake",initialize=True)
            self.assertEqual(m.call_count,1)
        self.assertEqual(first["status"],"paused_missing_quota")
    def test_no_key_no_state(self):
        with patch.object(self.provider,"complete") as m:
            with self.assertRaisesRegex(ValueError,"missing_key"):
                self.call(initialize=True)
            m.assert_not_called()
if __name__=="__main__":
    unittest.main()
