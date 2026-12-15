import os
import subprocess
import sys
import unittest
from pathlib import Path

from features.auditor.auditor_utils import ValidationError
from features.auditor.models.infrastructure_model import ExecutionContext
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


def test_runner_module_rejects_missing_command():
    src = Path(__file__).resolve().parents[1] / "src"
    result = subprocess.run(
        [sys.executable, "-B", "-m", "runner_controller"],
        env={**os.environ, "PYTHONPATH": str(src)},
        cwd=src.parent.parent,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.strip() == "academic_live_runner_stopped"
