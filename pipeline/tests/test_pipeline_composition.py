import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import pytest
from features.auditor.auditor_utils import ValidationError
from features.auditor.models.context import ExecutionContext
from features.auditor.models.experiment import ExperimentProfile
from features.auditor.protocols import academic_alignment
from features.auditor.tests.fixtures import (
    DEPLOYMENT,
    EXPERIMENT,
    IDENTITY,
    PROFILE_BLOB,
    PROFILE_PATH,
    PROFILE_ROOT,
    RUNTIME,
    STORAGE,
)
from features.auditor.tests.profile_fixture import ProfileFixture, blob, encode
from owner_controller import OwnerController
from pipeline_composition import compose_context, compose_experiment
from pipeline_composition import compose_journal as configured_store


class TestComposeContext(unittest.TestCase):
    def test_binds_reviewed_workflow_and_journal(self):
        context = compose_context(deployment=DEPLOYMENT, reviewed_revision="a" * 64)
        self.assertEqual(
            context, ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
        )
        store = configured_store(context=context, experiment=EXPERIMENT)
        altered = replace(context, identity=replace(IDENTITY, workflow_id=IDENTITY.workflow_id + 1))
        with self.assertRaisesRegex(ValidationError, "execution_workflow_binding"):
            configured_store(context=altered, experiment=EXPERIMENT)
        with self.assertRaisesRegex(ValidationError, "execution_workflow_binding"):
            OwnerController(store, context=altered, experiment=EXPERIMENT)
        altered_runtime = replace(context, runtime=replace(RUNTIME, claim_poll_seconds=2))
        with self.assertRaisesRegex(ValidationError, "execution_runtime_binding"):
            configured_store(context=altered_runtime, experiment=EXPERIMENT)
        with self.assertRaisesRegex(ValidationError, "execution_runtime_binding"):
            OwnerController(store, context=altered_runtime, experiment=EXPERIMENT)


class TestComposeExperiment(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = ProfileFixture(self.root)
        self.entry = self.fixture.entry

    def compose(self, path, pin):
        return compose_experiment(
            profile_path=path,
            expected_blob=pin,
            repository_root=self.root,
            method=academic_alignment,
        )

    def test_requires_exact_profile_pin(self):
        path = self.entry["profile"]
        pin = self.entry["git_blob_sha256"]
        self.assertEqual(self.compose(path, pin), self.fixture.experiment)
        with self.assertRaisesRegex(ValidationError, "profile_digest"):
            self.compose(path, "0" * 64)

    def test_does_not_require_completed_results(self):
        path = self.entry["profile"]
        doc = json.loads((self.root / path).read_bytes())
        expected = {path, *(ref["path"] for ref in doc["inputs"].values())}
        self.assertEqual(
            {p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()},
            expected,
        )
        experiment = self.compose(path, self.entry["git_blob_sha256"])
        self.assertIsInstance(experiment.profile, ExperimentProfile)
        self.assertEqual(experiment, self.fixture.experiment)

    def test_selects_another_explicitly_reviewed_profile(self):
        original_path = self.entry["profile"]
        original_pin = self.entry["git_blob_sha256"]
        original = self.fixture.experiment
        doc = json.loads((self.root / original_path).read_bytes())
        doc["experiment_id"] = doc["preparation"]["experiment_id"] = "another-experiment-fixture"
        raw = encode(doc)
        other_pin = blob(raw)
        for path in (original_path, str(Path(original_path).with_name("another-profile.json"))):
            with self.subTest(path=path):
                (self.root / path).write_bytes(raw)
                with self.assertRaisesRegex(ValidationError, "profile_digest"):
                    self.compose(path, original_pin)
                other = self.compose(path, other_pin)
                self.assertEqual(other.profile.experiment_id, "another-experiment-fixture")
                self.assertEqual(other.receipt_contexts(), original.receipt_contexts())
        self.assertEqual(
            compose_experiment(
                profile_path=PROFILE_PATH,
                expected_blob=PROFILE_BLOB,
                repository_root=PROFILE_ROOT,
                method=academic_alignment,
            ),
            EXPERIMENT,
        )


def test_compose_experiment_rejects_invalid_repository_root():
    with pytest.raises(ValidationError, match="profile_schema"):
        compose_experiment(
            profile_path=PROFILE_PATH,
            expected_blob=PROFILE_BLOB,
            repository_root=None,
            method=academic_alignment,
        )
