import unittest

from auditor.auditor_utils import ValidationError
from auditor.models.context import ExecutionContext
from auditor.tests.fixtures import DEPLOYMENT, IDENTITY, RUNTIME, STORAGE


class TestMain(unittest.TestCase):
    def test_requires_explicit_experiment(self):
        from auditor.controllers.runner import main

        context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
        with self.assertRaisesRegex(ValidationError, "execution_experiment_missing"):
            main(context=context)


class TestReadActivation(unittest.TestCase):
    def test_rejects_symlink_and_oversized_input(self):
        import tempfile
        from pathlib import Path

        from auditor.controllers.runner import read_activation
        from auditor.experiment.experiment_authorization import MAX_CONFIG_BYTES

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
