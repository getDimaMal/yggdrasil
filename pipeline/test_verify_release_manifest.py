import copy
import json
import unittest
from verify_release_manifest import ROOT, MANIFEST, blob_sha, sha, shape, verify, git

class ManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m=json.loads((ROOT/MANIFEST).read_bytes())
        cls.historical={o["path"]:git(ROOT,"show",o["commit"]+":"+o["path"])
                        for o in cls.m["repository_objects"]}
    def test_git_blob_not_file_hash(self):
        self.assertNotEqual(blob_sha(b"abc"),sha(b"abc"))
    def test_shape(self):
        shape(self.m)
    def test_unknown_dependency(self):
        m=copy.deepcopy(self.m)
        m["generated"][0]["inputs"]=["nonexistent"]
        with self.assertRaisesRegex(ValueError,"lineage_order"):
            shape(m)
    def test_invalid_digest(self):
        m=copy.deepcopy(self.m)
        m["sources"][0]["sha256"]="invalid"
        with self.assertRaisesRegex(ValueError,"source_pin"):
            shape(m)
    def test_path_escape(self):
        m=copy.deepcopy(self.m)
        m["repository_objects"][0]["path"]="../secret"
        with self.assertRaisesRegex(ValueError,"unsafe_manifest_path"):
            shape(m)
    def test_actual_manifest(self):
        report=verify(ROOT,self.m,read_historical=lambda o:self.historical[o["path"]])
        self.assertEqual(report["provisional_reviews_verified"],4)
        self.assertEqual(report["relation_agreements"],1)
        self.assertEqual(report["grade_agreements"],4)
        self.assertEqual(report["total_tokens"],5883)
        self.assertEqual(report["api_calls"],0)
    def test_tampered_history(self):
        with self.assertRaisesRegex(ValueError,"historical_blob_mismatch"):
            verify(ROOT,self.m,read_historical=lambda o:self.historical[o["path"]]+b"\n")
    def test_wrong_summary(self):
        m=copy.deepcopy(self.m)
        m["inference"]["total_tokens"]=0
        with self.assertRaisesRegex(ValueError,"summary_binding"):
            verify(ROOT,m,read_historical=lambda o:self.historical[o["path"]])

if __name__=="__main__":
    unittest.main()
