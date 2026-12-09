import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from ai_analytical_auditor import process,validate,RIGHTS_GATE

def fixture():
    def node(i):
        return {"id":i,"statement_code":i,"grades":"6","description_sha256":"digest"}
    task={"task_id":"synthetic-1","washington":{"node":node("w"),"ancestors_by_distance":[]},
          "virginia":{"node":node("v"),"ancestors_by_distance":[]}}
    descriptions={"w":{"description":"Calculate a fraction"},"v":{"description":"Compare fractions"}}
    result={"relation":"partial_overlap","grade_comparison":"same_or_overlapping",
            "rationale":"The tasks involve different operations on fractions.",
            "wa_components":["fraction computation"],"va_components":["fraction ordering"],
            "evidence_ids":["w","v"]}
    return task,descriptions,result

class AuditorTests(unittest.TestCase):
    def test_dry_run_never_calls_api(self):
        t,d,r=fixture()
        with tempfile.TemporaryDirectory() as tmp:
            def forbidden(*args):
                self.fail("API called during dry run")
            report=process([t],d,Path(tmp),transport=forbidden)
            self.assertEqual(report["api_calls"],0)
            self.assertFalse((Path(tmp)/"decisions.json").exists())
    def test_live_gate(self):
        t,d,r=fixture()
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"AUDITOR_RIGHTS_APPROVAL":""}):
            with self.assertRaisesRegex(ValueError,"approval missing"):
                process([t],d,Path(tmp),True,"fake")
    def test_mock_live_output(self):
        t,d,r=fixture()
        def mock(body,key):
            self.assertFalse(body["store"])
            self.assertEqual(body["max_output_tokens"],1600)
            self.assertTrue(body["text"]["format"]["strict"])
            return r,{"response_id":"mock","model":"mock","input_tokens":100,"output_tokens":50}
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"AUDITOR_RIGHTS_APPROVAL":RIGHTS_GATE}):
            report=process([t],d,Path(tmp),True,"fake",mock)
            self.assertEqual(report["api_calls"],1)
            self.assertEqual(report["accepted_labels"],0)
            self.assertTrue((Path(tmp)/"decisions.json").exists())
    def test_invalid_evidence_rejected(self):
        t,d,r=fixture()
        r["evidence_ids"]=["w","invented"]
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"AUDITOR_RIGHTS_APPROVAL":RIGHTS_GATE}):
            with self.assertRaisesRegex(RuntimeError,"Review stopped"):
                process([t],d,Path(tmp),True,"fake",lambda *_:(r,{}))
            self.assertFalse((Path(tmp)/"decisions.json").exists())
    def test_duplicate_tasks_rejected(self):
        t,d,r=fixture()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,"Duplicate"):
                process([t,t],d,Path(tmp))

if __name__=="__main__":
    unittest.main()
