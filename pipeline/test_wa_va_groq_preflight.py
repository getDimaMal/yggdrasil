import json
import unittest
from pathlib import Path
from unittest.mock import patch

from wa_va_groq_preflight import (
    descriptors, enrich, verify_descriptor, plan, check_rights, sha, RIGHTS_FILE,
    NODES_SHA, TASKS_SHA, CC_BY, RELEASE,
)

def fixture():
    tasks=[]
    verified={}
    for j in range(4):
        sides={}
        for s,jurisdiction in (("washington","Washington"),("virginia","Virginia")):
            ident=f"{j}:{s}"
            description="Calculate the area of a square."
            n={"id":ident,"license":CC_BY,"attribution":"Synthetic test attribution",
                "author":"Synthetic author","case_uuid":ident,"case_uri":"https://example.com/"+ident,
                "statement_code":str(j),"grades":"6","jurisdiction":jurisdiction,
                "description_sha256":sha(description.encode()),"source_version":RELEASE}
            sides[s]={"node":n,"ancestors_by_distance":[]}
            verified[ident]={"descriptor":n,"description":description}
        tasks.append({"task_id":str(j),**sides})
    prior={"source_sha256":NODES_SHA,"primary_tasks_sha256":TASKS_SHA,
           "decisions":[{"task_id":t["task_id"]} for t in tasks]}
    return tasks,verified,prior

class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.review=json.loads(RIGHTS_FILE.read_text())
        self.tasks,self.verified,self.prior=fixture()
    def test_dry_only_and_no_text(self):
        r=plan(self.tasks,self.verified,self.review,self.prior)
        self.assertEqual(r["prepared_requests"],4)
        self.assertEqual(r["api_calls"],0)
        self.assertFalse(r["rights"]["live_enabled"])
        self.assertNotIn("Calculate the area",json.dumps(r))
        self.assertEqual(r["verified_descriptors"],8)
    def test_enrich_frozen_descriptors(self):
        from copy import deepcopy
        tasks=deepcopy(self.tasks)
        case=list(descriptors(tasks).values())
        rows=deepcopy(case)
        for node in descriptors(tasks).values():
            node.pop("author")
            node.pop("jurisdiction")
        restored=enrich(tasks,rows)
        self.assertEqual(restored,self.tasks)
        rows[0]["case_uuid"]="wrong"
        with self.assertRaisesRegex(ValueError,"frozen_descriptor_conflict"):
            enrich(tasks,rows)
    def test_missing_evidence(self):
        self.verified.pop(next(iter(self.verified)))
        with self.assertRaisesRegex(ValueError,"incomplete_evidence"):
            plan(self.tasks,self.verified,self.review,self.prior)
    def test_missing_attribution(self):
        self.tasks[0]["washington"]["node"]["attribution"]=""
        with self.assertRaisesRegex(ValueError,"missing_license_or_credit"):
            descriptors(self.tasks)
    def test_rights_record_wrong_release(self):
        self.review["release"]="unknown"
        with self.assertRaisesRegex(ValueError,"rights_record_source_mismatch"):
            check_rights(self.review)
    def test_no_live_even_if_approval_edited(self):
        self.review["permissions"]["external_api_processing"]="approved"
        self.assertFalse(check_rights(self.review)["live_enabled"])
    def test_oversize_held_without_truncation(self):
        self.verified["0:washington"]["description"]="a"*9000
        r=plan(self.tasks,self.verified,self.review,self.prior)
        self.assertEqual(r["oversize_held"],1)
        self.assertEqual(r["prepared_requests"],3)
        self.assertIsNone(r["tasks"][0]["request_sha256"])
    def test_prior_hash_mismatch(self):
        self.prior["primary_tasks_sha256"]="wrong"
        with self.assertRaisesRegex(ValueError,"prior_sample_mismatch"):
            plan(self.tasks,self.verified,self.review,self.prior)

if __name__=="__main__":
    unittest.main()
