import unittest
from auditor.models.context import ExecutionContext
from auditor.models.integrity import ValidationError
from auditor.tests.fixtures import IDENTITY
from auditor.tests.fixtures import STORAGE
from auditor.tests.fixtures import DEPLOYMENT
from auditor.tests.fixtures import RUNTIME


class TestMain(unittest.TestCase):
    def test_requires_explicit_experiment(self):
        from auditor.controllers.runner import main
        context = ExecutionContext(IDENTITY, STORAGE, "a"*64, DEPLOYMENT, RUNTIME)
        with self.assertRaisesRegex(ValidationError, "execution_experiment_missing"):
            main(context=context)


class TestReadActivation(unittest.TestCase):
    def test_rejects_symlink_and_oversized_input(self):
        from pathlib import Path
        import tempfile
        from auditor.controllers.runner import read_activation
        from auditor.services.authorization import MAX_CONFIG_BYTES
        from auditor.adapters.github import read_event, MAX_EVENT_BYTES
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            reader, limit, code = read_activation, MAX_CONFIG_BYTES, "academic_activation_config"
            path = root / "input.json"
            path.write_bytes(b"{}")
            self.assertEqual(reader(path), b"{}" if reader is read_activation else {})
            link = root / "link.json"
            link.symlink_to(path)
            with self.assertRaisesRegex(ValidationError, code):
                reader(link)
            link.unlink()
            with path.open("wb") as stream:
                stream.truncate(limit+1)
            with self.assertRaisesRegex(ValidationError, code):
                reader(path)
