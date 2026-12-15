"""Offline regression checks for registered experiment selection."""

import os
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest

from features.auditor.auditor_utils import ValidationError
from features.inventory import DataInventoryService, ExperimentInventoryService

from pipeline.tests.readiness_cli import resolve_registered_profile, verify_profile


def register(root, study, name, role="profile"):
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


def test_selects_unique_registered_profile_and_rejects_tampering():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        register(root, "study-a", "run")
        path, row = resolve_registered_profile(root, "run")
        assert path == "data/studies/study-a/experiments/run/manifest.json"
        (root / row["path"]).write_bytes(b"[]")
        with pytest.raises(ValueError, match="artifact_blob_mismatch"):
            resolve_registered_profile(root, "run")


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("", "registered_experiment_id"),
        ("missing", "registered_experiment_id"),
        ("../run", "registered_experiment_id"),
        ("no-profile", "registered_experiment_profile"),
    ],
)
def test_unknown_and_missing_profile_rejected_before_source_acquisition(name, code):
    with (
        tempfile.TemporaryDirectory() as directory,
        patch(
            "features.auditor.experiment.LearningCommonsAdapter.stream_source",
            side_effect=AssertionError("network"),
        ) as stream,
    ):
        root = Path(directory)
        register(root, "study-a", "no-profile", "result")
        with pytest.raises(ValidationError, match=code):
            verify_profile(name, root=root)
        stream.assert_not_called()


def test_ambiguous_directory_ids_rejected():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        register(root, "study-a", "run")
        register(root, "study-b", "run")
        with pytest.raises(ValidationError, match="registered_experiment_id"):
            resolve_registered_profile(root, "run")


def test_readiness_module_exposes_explicit_experiment_selection():
    src = Path(__file__).resolve().parents[1] / "src"
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pipeline.tests.readiness_cli", "--help"],
        env={**os.environ, "PYTHONPATH": str(src)},
        cwd=src.parent.parent,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert "--experiment-id" in result.stdout
