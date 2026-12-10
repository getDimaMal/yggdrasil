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
        self.assertEqual(report["provisional_reviews_verified"],4)
        self.assertEqual(report["relation_agreements"],1)
        self.assertEqual(report["grade_agreements"],4)
        self.assertEqual(report["total_tokens"],5883)
        self.assertEqual(report["api_calls"],0)
    def test_tampered_evidence(self):
        with self.assertRaisesRegex(ValueError,"evidence_blob_mismatch"):
            verify(ROOT,self.m,read_file=lambda path:(ROOT/path).read_bytes()+b"\n")
    def test_tampered_implementation(self):
        with self.assertRaisesRegex(ValueError,"implementation_blob_mismatch"):
            verify(ROOT,self.m,read_file=lambda path:(ROOT/path).read_bytes()+
                   (b"\n" if path.startswith("pipeline/src/") else b""))

    def test_wrong_summary(self):
        m=copy.deepcopy(self.m)
        m["inference"]["total_tokens"]=0
        with self.assertRaisesRegex(ValueError,"summary_binding"):
            verify(ROOT,m)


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
        # The frozen verifier remains secret-free. The only permitted extra job
        # is an owner-authorized, parent-pinned one-shot synthetic probe, after verify.
        manual_job = "\n  synthetic-smoke:\n    name: YGG-046 authorized Gemini synthetic probe\n    if: ${{ github.event_name == 'push' && github.ref == 'refs/heads/feature/ygg-046-multi-agent-validation' && github.run_attempt == 1 && github.actor == 'getDimaMal' && github.event.before == 'dc5d9cee78699b14786cb6a1a2c50563e46e5eafad80e6d7d513d14ca18a98c3' && github.event.head_commit.message == 'YGG-046 activate single Gemini Flash alternate candidate probe 2026-12-10' }}\n    needs: verify\n    uses: ./.github/workflows/ygg046-synthetic-smoke.yml\n    secrets:\n      GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}\n"
        if "\n  synthetic-smoke:\n" in ci:
            self.assertTrue(ci.endswith(manual_job))
            ci=ci[:-len(manual_job)]
            smoke=(folder/"ygg046-synthetic-smoke.yml").read_text(encoding="utf-8")
            self.assertIn("on:\n  workflow_call:\n    secrets:\n",smoke)
            self.assertIn("    if: ${{ github.event_name == 'push' && github.ref == 'refs/heads/feature/ygg-046-multi-agent-validation' && github.run_attempt == 1 && github.actor == 'getDimaMal' && github.event.before == 'dc5d9cee78699b14786cb6a1a2c50563e46e5eafad80e6d7d513d14ca18a98c3' && github.event.head_commit.message == 'YGG-046 activate single Gemini Flash alternate candidate probe 2026-12-10' }}",smoke)
            self.assertIn("    environment: ai-auditor-pilot\n",smoke)
            self.assertIn("permissions:\n  contents: read\n",smoke)
            self.assertIn("run: python pipeline/tools/ygg046_smoke.py --confirm-free --providers gemini\n",smoke)
            for forbidden in ("secrets: inherit", "contents: write", "pull_request_target",
                              "git push", "schedule:", "workflow_run:", "workflow_dispatch:",
                              "\n  push:", "\n  pull_request:"):
                self.assertNotIn(forbidden,smoke)
            import re
            self.assertEqual(sorted(re.findall(r"secrets\.([A-Z_]+)",smoke)),
                             ["GEMINI_API_KEY"])
        else:
            self.assertFalse((folder/"ygg046-synthetic-smoke.yml").exists())
        for forbidden in ("secrets.", "contents: write", "pull_request_target", "git push",
                          "GROQ_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "download-artifact",
                          "schedule:", "workflow_run:"):
            self.assertNotIn(forbidden,ci)
        self.assertIn("contents: read",ci)
        self.assertIn("pull_request:",ci)

if __name__=="__main__":
    unittest.main()
