from dataclasses import replace
import unittest
from auditor.models.context import ExecutionContext
from auditor.models.integrity import ValidationError
from auditor.controllers.owner import OwnerController
from auditor.services.owner import compose_journal as configured_store
from auditor.tests.fixtures import EXPERIMENT
from auditor.tests.fixtures import IDENTITY
from auditor.tests.fixtures import STORAGE
from auditor.tests.fixtures import DEPLOYMENT
from auditor.tests.fixtures import RUNTIME
import json
import tempfile
from auditor.tests.fixtures import receipt_contexts
from auditor.tests.fixtures import profile_checkout
from auditor.tests.fixtures import PROFILE_PATH
from auditor.tests.fixtures import PROFILE_BLOB
from auditor.models.integrity import digest
from auditor.tests.fixtures import PROFILE_ROOT


class TestComposeContext(unittest.TestCase):
    def test_binds_reviewed_workflow_and_journal(self):
        from auditor import compose_context
        context = compose_context(deployment=DEPLOYMENT, reviewed_revision="a"*64)
        self.assertEqual(context, ExecutionContext(IDENTITY, STORAGE, "a"*64, DEPLOYMENT, RUNTIME))
        store = configured_store(configuration=STORAGE, context=context, experiment=EXPERIMENT)
        altered = replace(context, identity=replace(IDENTITY, workflow_id=IDENTITY.workflow_id+1))
        with self.assertRaisesRegex(ValidationError, "execution_workflow_binding"):
            configured_store(configuration=STORAGE, context=altered, experiment=EXPERIMENT)
        with self.assertRaisesRegex(ValidationError, "execution_workflow_binding"):
            OwnerController(store, context=altered, experiment=EXPERIMENT)
        altered_runtime = replace(context, runtime=replace(RUNTIME, claim_poll_seconds=2))
        with self.assertRaisesRegex(ValidationError, "execution_runtime_binding"):
            configured_store(configuration=STORAGE, context=altered_runtime, experiment=EXPERIMENT)
        with self.assertRaisesRegex(ValidationError, "execution_runtime_binding"):
            OwnerController(store, context=altered_runtime, experiment=EXPERIMENT)


class TestComposeExperiment(unittest.TestCase):
    def _setup_current_profile(self):
        from pathlib import Path
        from auditor.tests.profile_fixture import ProfileFixture

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = ProfileFixture(self.root)
        self.entry = self.fixture.entry
        self.experiment = self.fixture.experiment
        self.profile = self.experiment.profile

    def test_requires_exact_profile_pin(self):
        from auditor import compose_experiment
        from auditor.protocols import academic_alignment
        from auditor.tests.fixtures import PROFILE_ROOT as ROOT, PROFILE_PATH, PROFILE_BLOB
        original = EXPERIMENT
        self.assertEqual(compose_experiment(profile_path=PROFILE_PATH,
            expected_blob=PROFILE_BLOB, repository_root=ROOT, method=academic_alignment), original)
        with self.assertRaisesRegex(ValidationError, "profile_digest"):
            compose_experiment(profile_path=PROFILE_PATH, expected_blob="0"*64,
                repository_root=ROOT, method=academic_alignment)

    def test_selects_another_explicitly_reviewed_profile(self):
        import json
        import tempfile
        from auditor import compose_experiment
        from auditor.protocols import academic_alignment
        from auditor.models.integrity import digest
        from auditor.tests.fixtures import profile_checkout, PROFILE_PATH, PROFILE_BLOB
        original = EXPERIMENT
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            path = root / PROFILE_PATH
            doc = json.loads(path.read_bytes())
            doc["experiment_id"] = doc["preparation"]["experiment_id"] = "offline-fixture"
            raw = json.dumps(doc).encode()
            path.write_bytes(raw)
            with self.assertRaisesRegex(ValidationError, "profile_digest"):
                compose_experiment(profile_path=PROFILE_PATH, expected_blob=PROFILE_BLOB,
                    repository_root=root, method=academic_alignment)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            other = compose_experiment(profile_path=PROFILE_PATH, expected_blob=pin,
                repository_root=root, method=academic_alignment)
            self.assertEqual(other.profile.experiment_id, "offline-fixture")
            self.assertEqual(other.receipt_contexts(), original.receipt_contexts())
            self.assertEqual(EXPERIMENT, original)

    def test_does_not_require_completed_results(self):
        self._setup_current_profile()
        from pathlib import Path
        from shutil import copyfile
        from auditor import compose_experiment
        from auditor.protocols import academic_alignment
        from auditor.models.experiment import ExperimentProfile
        entry = self.entry
        doc = json.loads((self.root / entry["profile"]).read_bytes())
        self.assertIs(type(self.profile), ExperimentProfile)
        self.assertNotIn("evidence", doc)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for path in [entry["profile"], *(r["path"] for r in doc["inputs"].values())]:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                copyfile(self.root / path, target)
            self.assertEqual(compose_experiment(profile_path=entry["profile"],
                expected_blob=entry["git_blob_sha256"], repository_root=root,
                method=academic_alignment), self.experiment)

    def test_accepts_additional_explicitly_reviewed_profile(self):
        self._setup_current_profile()
        from pathlib import Path
        from shutil import copyfile
        from auditor import compose_experiment
        from auditor.protocols import academic_alignment
        from auditor.models.integrity import encode
        entry = self.entry
        doc = json.loads((self.root / entry["profile"]).read_bytes())
        ident = "another-experiment-fixture"
        doc["experiment_id"] = doc["preparation"]["experiment_id"] = ident

        def blob(raw):
            return digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for ref in doc["inputs"].values():
                target = root / ref["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                copyfile(self.root / ref["path"], target)
            path = (root / entry["profile"]).with_name(ident + ".json")
            raw = encode(doc)
            path.write_bytes(raw)
            other = compose_experiment(profile_path=path.relative_to(root).as_posix(),
                expected_blob=blob(raw), repository_root=root, method=academic_alignment)
            self.assertEqual(other.profile.experiment_id, ident)
            self.assertEqual(other.receipt_contexts(), self.experiment.receipt_contexts())
