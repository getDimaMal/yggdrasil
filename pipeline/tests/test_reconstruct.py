"""Offline checks for explicit reconstruction orchestration and inventory selection."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from auditor.models.integrity import ValidationError
from auditor.tests.readiness_cli import registered_profile, verify_profile
from experiment_storage import finalize_experiment
from reconstruct import reconstruct
from validate_manifest import ROOT, MANIFEST


class TestReconstruct(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((ROOT / MANIFEST).read_bytes())
        self.calls = []
        self.generated_root = None

    def fake_stage(self, argv, *, cwd, check):
        self.assertEqual(cwd, ROOT)
        self.assertTrue(check)
        stage = Path(argv[1]).stem
        output = Path(argv[argv.index("--output") + 1])
        self.assertNotEqual(output.parent, ROOT)
        self.assertIn(output.name, ("frameworks", "matching", "review"))
        self.generated_root = output.parent
        self.calls.append(stage)
        output.mkdir()
        for row in self.manifest["generated"]:
            if row["stage"] == output.name:
                (output / row["file"]).write_bytes((ROOT / row["path"]).read_bytes())
        if stage == "matching":
            self.assertTrue(Path(argv[argv.index("--case") + 1]).is_file())
        if stage == "review":
            self.assertTrue(Path(argv[argv.index("--edges") + 1]).is_file())
            self.assertTrue(Path(argv[argv.index("--matching") + 1]).is_dir())

    def test_runs_existing_stages_and_verifies_all_pinned_bytes(self):
        before = (ROOT / MANIFEST).read_bytes()
        report = reconstruct(ROOT, run=self.fake_stage)
        self.assertEqual(self.calls, ["sources", "matching", "review"])
        self.assertEqual(report["byte_identical_rebuilt_files"], len(self.manifest["generated"]))
        self.assertEqual(report["additional_provider_calls"], 0)
        self.assertFalse(report["git_history_required"])
        self.assertFalse(self.generated_root.exists())
        self.assertEqual((ROOT / MANIFEST).read_bytes(), before)

    def test_rejects_changed_rebuilt_bytes_and_cleans_temporary_output(self):
        def changed(argv, **kwargs):
            self.fake_stage(argv, **kwargs)
            if self.calls[-1] == "review":
                row = next(r for r in self.manifest["generated"] if r["stage"] == "review")
                path = self.generated_root / row["stage"] / row["file"]
                path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "generated_bytes_mismatch"):
            reconstruct(ROOT, run=changed)
        self.assertFalse(self.generated_root.exists())


class TestRegisteredProfile(unittest.TestCase):
    def test_frozen_profile_selected_by_owning_inventory(self):
        path, row = registered_profile(ROOT, "experiment-001")
        self.assertEqual(path, "data/studies/wa-va-math/experiments/experiment-001/manifest.json")
        profile = json.loads((ROOT / row["path"]).read_bytes())
        self.assertEqual(profile["preparation"]["descriptor_count"], 35)
        self.assertEqual(len(profile["preparation"]["requests"]), 12)
        _, other = registered_profile(ROOT, "experiment-002")
        self.assertNotEqual(row["git_blob_sha256"], other["git_blob_sha256"])

    def test_unknown_and_legacy_ids_rejected_before_source_acquisition(self):
        with patch("auditor.adapters.learning_commons.stream_frozen_source",
                   side_effect=AssertionError("network")) as stream:
            for experiment_id, code in (("", "registered_experiment_id"),
                                        ("missing", "registered_experiment_id"),
                                        ("../experiment-001", "registered_experiment_id"),
                                        ("pilot-v1", "registered_experiment_profile")):
                with self.subTest(experiment_id=experiment_id), self.assertRaisesRegex(ValidationError, code):
                    verify_profile(experiment_id)
            stream.assert_not_called()

    def test_ambiguous_directory_ids_rejected(self):
        from hashlib import sha256
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for study in ("study-a", "study-b"):
                owner = root / "data/studies" / study / "experiments/run"
                owner.mkdir(parents=True)
                raw = b"{}"
                (owner / "profile.json").write_bytes(raw)
                finalize_experiment(root, study, "run",
                    {"profile.json": ("profile", sha256(raw).hexdigest())},
                    provenance={"fixture": True})
            with self.assertRaisesRegex(ValidationError, "registered_experiment_id"):
                registered_profile(root, "run")
