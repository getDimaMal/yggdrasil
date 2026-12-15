"""Offline regression checks for registered experiment selection."""

import os
import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from features.auditor.auditor_utils import ValidationError
from features.auditor.tests.readiness_cli import registered_profile, verify_profile
from features.inventory import DataInventoryService, ExperimentInventoryService


class TestRegisteredProfile(unittest.TestCase):
    def register(self, root, study, name, role="profile"):
        owner = root / "data/studies" / study / "experiments" / name
        owner.mkdir(parents=True)
        raw = b"{}"
        (owner / "profile.json").write_bytes(raw)
        inventory = ExperimentInventoryService(DataInventoryService(root))
        inventory.finalize_inventory(
            study,
            name,
            {"profile.json": (role, sha256(raw).hexdigest())},
            provenance={"fixture": True},
        )

    def test_selects_unique_registered_profile_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.register(root, "study-a", "run")
            path, row = registered_profile(root, "run")
            self.assertEqual(path, "data/studies/study-a/experiments/run/manifest.json")
            (root / row["path"]).write_bytes(b"[]")
            with self.assertRaisesRegex(ValueError, "artifact_blob_mismatch"):
                registered_profile(root, "run")

    def test_unknown_and_missing_profile_rejected_before_source_acquisition(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch(
                "features.auditor.experiment.LearningCommonsAdapter.stream_source",
                side_effect=AssertionError("network"),
            ) as stream,
        ):
            root = Path(directory)
            self.register(root, "study-a", "no-profile", "result")
            for name, code in (
                ("", "registered_experiment_id"),
                ("missing", "registered_experiment_id"),
                ("../run", "registered_experiment_id"),
                ("no-profile", "registered_experiment_profile"),
            ):
                with self.subTest(name=name), self.assertRaisesRegex(ValidationError, code):
                    verify_profile(name, root=root)
            stream.assert_not_called()

    def test_ambiguous_directory_ids_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.register(root, "study-a", "run")
            self.register(root, "study-b", "run")
            with self.assertRaisesRegex(ValidationError, "registered_experiment_id"):
                registered_profile(root, "run")


def test_legacy_readiness_entry_point_delegates():
    src = Path(__file__).resolve().parents[1] / "src"
    code = """
from auditor.tests.readiness_cli import main, registered_profile, verify_profile
from features.auditor.tests import readiness_cli
assert main is readiness_cli.main
assert registered_profile is readiness_cli.registered_profile
assert verify_profile is readiness_cli.verify_profile
"""
    subprocess.run(
        [sys.executable, "-B", "-c", code],
        env={**os.environ, "PYTHONPATH": str(src)},
        cwd=src.parent.parent,
        check=True,
        timeout=30,
    )
