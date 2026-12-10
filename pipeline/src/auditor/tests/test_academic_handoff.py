import unittest
from auditor.adapters import ValidationError
from auditor.tests.support.academic_handoff import (SCHEMA, PUBLISH, HANDOFF, activation_record,
    verify_observation)
from auditor.academic_gate import JOB
from auditor.planning import EVIDENCE_BLOB

class AcademicHandoffTests(unittest.TestCase):
    def setUp(self):
        self.context={"revision":"b"*64,"parent_revision":"a"*64,"run_id":"123"}
        self.record={"schema":SCHEMA,"mode":"read_only_probe","activation_sha":"b"*64,
            "reviewed_revision":"a"*64,"run_id":"123","run_attempt":1,"job":JOB,
            "job_id":"456","evidence_blob":EVIDENCE_BLOB,"execution_authorized":False}
        self.facts=dict(tip="c"*64,parents=["b"*64],message=PUBLISH,changes=["A\t"+HANDOFF])
    def test_observation_never_grants_authority(self):
        r=verify_observation(self.context,self.record,**self.facts)
        self.assertIs(r["execution_authorized"],False)
        self.assertEqual(r["provider_calls"],0)
        self.assertIs(activation_record("a"*64)["execution_authorized"],False)
    def test_reject_changed_observation(self):
        for k,v in (("run_id","124"),("run_attempt",2),("job_id","0"),
                    ("job","verify"),("reviewed_revision","c"*64),
                    ("evidence_blob","d"*64),("execution_authorized",True)):
            with self.subTest(field=k),self.assertRaises(ValidationError):
                verify_observation(self.context,dict(self.record,**{k:v}),**self.facts)
    def test_reject_changed_commit(self):
        for f in (dict(parents=["a"*64]),dict(message="other"),
                  dict(changes=["A\t"+HANDOFF,"M\tpipeline/src/auditor/transport.py"])):
            with self.assertRaises(ValidationError):
                verify_observation(self.context,self.record,**{**self.facts,**f})
