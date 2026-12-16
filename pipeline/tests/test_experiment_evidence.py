"""Verify every retained finalized experiment using the current contract."""

from pathlib import Path

from core.files import FileService
from features.auditor import ExperimentInventoryService
from features.auditor.protocols import academic_alignment
from pipeline_composition import verify_finalized_experiment

ROOT = Path(__file__).resolve().parents[2]


def test_retained_execution_evidence(subtests):
    local = ExperimentInventoryService(FileService(ROOT)).load_inventory()
    for manifest_path in local:
        with subtests.test(manifest=manifest_path):
            verify_finalized_experiment(ROOT, manifest_path, method=academic_alignment)
