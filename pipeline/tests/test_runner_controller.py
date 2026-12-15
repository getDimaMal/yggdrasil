import os
import subprocess
import sys
import unittest
from pathlib import Path

from features.auditor.auditor_utils import ValidationError
from features.auditor.models.infrastructure import ExecutionContext
from features.auditor.tests.fixtures import DEPLOYMENT, IDENTITY, RUNTIME, STORAGE


class TestMain(unittest.TestCase):
    def test_requires_explicit_experiment(self):
        from runner_controller import main

        context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
        with self.assertRaisesRegex(ValidationError, "execution_experiment_missing"):
            main(context=context)


class TestReadActivation(unittest.TestCase):
    def test_rejects_symlink_and_oversized_input(self):
        import tempfile

        from features.auditor.experiment import MAX_CONFIG_BYTES
        from runner_controller import read_activation

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "input.json"
            path.write_bytes(b"{}")
            self.assertEqual(read_activation(path), b"{}")
            link = root / "link.json"
            link.symlink_to(path)
            with self.assertRaisesRegex(ValidationError, "academic_activation_config"):
                read_activation(link)
            link.unlink()
            with path.open("wb") as stream:
                stream.truncate(MAX_CONFIG_BYTES + 1)
            with self.assertRaisesRegex(ValidationError, "academic_activation_config"):
                read_activation(path)


def test_protected_entry_points_delegate_to_pipeline():
    src = Path(__file__).resolve().parents[1] / "src"
    code = """
from auditor.controllers.owner import OwnerController as legacy_owner
from auditor.controllers.runner import main as legacy_runner
from auditor.controllers.runner import workflow_preflight as legacy_preflight
from pipeline_composition import compose_owner
from runner_controller import main, workflow_preflight
assert legacy_owner is compose_owner
assert legacy_runner is main
assert legacy_preflight is workflow_preflight
"""
    subprocess.run(
        [sys.executable, "-B", "-c", code],
        env={**os.environ, "PYTHONPATH": str(src)},
        cwd=src.parent.parent,
        check=True,
        timeout=30,
    )
