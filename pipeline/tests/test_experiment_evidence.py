"""Verify every retained finalized experiment using the current contract."""

import unittest
from pathlib import Path

from auditor.controllers.composition import verify_finalized_experiment
from auditor.protocols import academic_alignment
from features.data_registry import load_data_inventory

ROOT = Path(__file__).resolve().parents[2]


class TestExperimentEvidence(unittest.TestCase):
    def test_retained_execution_evidence(self):
        _, local = load_data_inventory(ROOT)
        for manifest_path in local:
            with self.subTest(manifest=manifest_path):
                verify_finalized_experiment(ROOT, manifest_path, method=academic_alignment)
