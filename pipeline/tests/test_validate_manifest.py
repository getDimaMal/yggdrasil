import copy
import json
import unittest
from validate_manifest import ROOT, MANIFEST, blob_sha, sha, shape, verify

class ManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m=json.loads((ROOT/MANIFEST).read_bytes())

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
        m["evidence_objects"][0]["path"]="../secret"
        with self.assertRaisesRegex(ValueError,"unsafe_manifest_path"):
            shape(m)
    def test_actual_manifest(self):
        report=verify(ROOT,self.m)
        self.assertEqual(report["generated_files_verified"],7)
        self.assertEqual(report["evidence_files_verified"],2)
        self.assertEqual(report["accepted_labels"],0)
        self.assertFalse(report["git_history_required"])
        self.assertEqual(report["api_calls"],0)
    def test_tampered_evidence(self):
        with self.assertRaisesRegex(ValueError,"evidence_blob_mismatch"):
            verify(ROOT,self.m,read_file=lambda path:(ROOT/path).read_bytes()+b"\n")
    def test_tampered_implementation(self):
        with self.assertRaisesRegex(ValueError,"implementation_blob_mismatch"):
            verify(ROOT,self.m,read_file=lambda path:(ROOT/path).read_bytes()+
                   (b"\n" if path.startswith("pipeline/src/") else b""))

    def test_source_and_method_are_not_execution_authority(self):
        for section,key in (("scientific_protocol","execution_authorized"),
                            ("operational_scope","live_inference")):
            m=copy.deepcopy(self.m)
            m[section][key]=True
            with self.assertRaisesRegex(ValueError,"execution_not_authorized"):
                shape(m)

    def test_trial_evidence_cannot_enter_release_manifest(self):
        m=copy.deepcopy(self.m)
        m["evidence_objects"].append({"path":"data/trial.json",
            "git_blob_sha256":"a"*64,"role":"trial_results"})
        with self.assertRaisesRegex(ValueError,"evidence_set"):
            shape(m)

    def test_frozen_data_structure(self):
        from validate_data import verify_data
        result=verify_data(ROOT)
        self.assertEqual(result["files"],7)
        self.assertEqual(result["primary_tasks"],96)
        self.assertEqual(result["directional_candidates"],27110)
        self.assertEqual(result["cc_by_credited_rows"],8231)

    def test_release_workflow_boundary(self):
        folder=ROOT/".github/workflows"
        active={p.name for p in folder.iterdir() if p.is_file()
                and p.name.startswith("knowledge-") and p.suffix in (".yml",".yaml")}
        self.assertEqual(active,{"knowledge-release-v01.yml"})
        self.assertFalse((ROOT/"pipeline/experiments").exists())
        ci=(folder/"knowledge-release-v01.yml").read_text(encoding="utf-8")
        for forbidden in ("secrets.", "contents: write", "pull_request_target", "git push",
                          "GROQ_API_KEY", "OPENAI_API_KEY", "download-artifact",
                          "schedule:", "workflow_run:"):
            self.assertNotIn(forbidden,ci)
        self.assertIn("contents: read",ci)
        self.assertIn("pull_request:",ci)

if __name__=="__main__":
    unittest.main()
