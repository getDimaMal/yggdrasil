import unittest
from auditor.adapters import ValidationError
from auditor.tests.support.handoff import FILE, JOB, PUBLISH, SCHEMA, verify_handoff

class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.context={"revision":"a"*64,"run_id":"123"}
        self.record=dict(schema=SCHEMA,mode="synthetic_read_only",
            activation_sha="a"*64,run_id="123",run_attempt=1,job=JOB)
        self.args=dict(context=self.context,job=JOB,record=self.record,
            tip="b"*64,parents=["a"*64],message=PUBLISH,changes=["A\t"+FILE])
    def check(self,**changes):
        return verify_handoff(**{**self.args,**changes})
    def test_valid_is_never_inference_authority(self):
        r=self.check()
        self.assertFalse(r["execution_authorized"])
        self.assertEqual(r["inference_calls"],0)
    def test_wrong_run_attempt_or_job_rejected(self):
        for k,v in [("run_id","124"),("run_attempt",2),("run_attempt",True),
                    ("job","other"),("activation_sha","c"*64),("mode","live")]:
            with self.assertRaises(ValidationError):
                self.check(record=dict(self.record,**{k:v}))
        with self.assertRaises(ValidationError):
            self.check(job="other")
    def test_wrong_commit_or_extra_change_rejected(self):
        for change in [dict(tip="a"*64),dict(parents=["c"*64]),
                       dict(message="other"),dict(changes=["A\t"+FILE,"M\tpipeline/src/auditor/runtime.py"])]:
            with self.assertRaises(ValidationError):
                self.check(**change)
    def test_unknown_field_rejected(self):
        with self.assertRaises(ValidationError):
            self.check(record=dict(self.record,token="not_a_credential"))
