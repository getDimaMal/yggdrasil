import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

import pytest
from features.auditor import AuditorService
from features.auditor.auditor_utils import ValidationError, digest
from features.auditor.experiment import ExperimentManifestService
from features.auditor.journal import JournalStorage
from features.auditor.models.experiment_model import ExperimentProfile
from features.auditor.models.infrastructure_model import ExecutionContext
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
from pipeline_composition import (
    compose_auditor,
    compose_context,
    compose_experiment,
    compose_journal_checks,
    compose_planning,
)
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
            compose_auditor(store, context=altered, experiment=EXPERIMENT)
        altered_runtime = replace(context, runtime=replace(RUNTIME, claim_poll_seconds=2))
        with self.assertRaisesRegex(ValidationError, "execution_runtime_binding"):
            configured_store(context=altered_runtime, experiment=EXPERIMENT)
        with self.assertRaisesRegex(ValidationError, "execution_runtime_binding"):
            compose_auditor(store, context=altered_runtime, experiment=EXPERIMENT)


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
                self.assertEqual(other.build_receipt_contexts(), original.build_receipt_contexts())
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


class TestComposeAuditor(unittest.TestCase):
    def test_init_requires_reviewed_journal_checks(self):
        context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
        store = configured_store(context=context, experiment=EXPERIMENT)
        service = compose_auditor(store, context=context, experiment=EXPERIMENT)
        self.assertIs(type(service), AuditorService)
        self.assertIs(service.store, store)
        modified = replace(store.checks, activation=lambda *args, **kwargs: {})
        with self.assertRaisesRegex(ValidationError, "controller_store"):
            compose_auditor(
                JournalStorage(checks=modified, configuration=STORAGE),
                context=context,
                experiment=EXPERIMENT,
            )

    def test_init_reuses_composed_planning_for_authorization(self):
        context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
        store = configured_store(context=context, experiment=EXPERIMENT)
        with patch(
            "features.auditor.auditor_service.compose_planning", wraps=compose_planning
        ) as build:
            service = compose_auditor(store, context=context, experiment=EXPERIMENT)
        build.assert_called_once_with(EXPERIMENT)
        self.assertIs(service.authorization._planning, service.planning)

    def test_init_rejects_modified_execution_policy(self):
        from features.auditor.experiment import ExperimentService
        from features.auditor.tests.fixtures import EXPERIMENT
        from pipeline_composition import compose_journal

        context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
        reviewed = EXPERIMENT
        changed = replace(
            reviewed.profile, policy=replace(reviewed.profile.policy, spacing_seconds=62)
        )
        unreviewed = ExperimentService(changed, reviewed.method)
        with self.assertRaisesRegex(ValidationError, "execution_profile_binding"):
            compose_journal(context=context, experiment=unreviewed)
        store = compose_journal(context=context, experiment=reviewed)
        with self.assertRaisesRegex(ValidationError, "execution_profile_binding"):
            compose_auditor(store, context=context, experiment=unreviewed)

    def test_init_requires_explicit_context(self):
        with self.assertRaisesRegex(ValidationError, "execution_context_missing"):
            compose_auditor(None, experiment=EXPERIMENT)

    def test_init_requires_explicit_experiment(self):
        context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
        with self.assertRaisesRegex(ValidationError, "execution_experiment_missing"):
            compose_auditor(None, context=context)


@pytest.mark.parametrize(
    "changes", [{"finalize_inventory": lambda *args, **kwargs: None}, {"max_artifact_bytes": 1}]
)
def test_owner_rejects_unreviewed_inventory_dependencies(changes):
    context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
    store = configured_store(context=context, experiment=EXPERIMENT)
    modified = replace(store.checks, **changes)

    with pytest.raises(ValidationError, match="controller_store"):
        compose_auditor(
            JournalStorage(checks=modified, configuration=STORAGE),
            context=context,
            experiment=EXPERIMENT,
        )


class TestComposeJournal(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = ProfileFixture(self.root)
        self.entry = self.fixture.entry
        self.experiment = self.fixture.experiment
        self.profile = self.experiment.profile

    def test_rejects_other_journal(self):
        with self.assertRaisesRegex(ValidationError, "execution_identity_missing"):
            compose_journal_checks(self.experiment)
        with self.assertRaisesRegex(ValidationError, "execution_storage_profile"):
            configured_store(
                context=ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME),
                experiment=self.experiment,
            )
        bound = replace(STORAGE, profile_blob=self.profile.profile_blob)
        with self.assertRaisesRegex(ValidationError, "execution_context_missing"):
            configured_store(experiment=self.experiment)
        # Merely editing a configuration object cannot replace the independent pin.
        with self.assertRaisesRegex(ValidationError, "execution_storage_binding"):
            ExecutionContext(IDENTITY, bound, "a" * 64, DEPLOYMENT, RUNTIME)

    def test_binds_profile_and_independent_review(self):
        from features.auditor.auditor_utils import encode

        raw = encode(
            {
                "schema": "experiment-infrastructure",
                "version": 3,
                "profile_blob": self.profile.profile_blob,
                "workflow": asdict(IDENTITY),
                "runtime": asdict(RUNTIME),
                "journal": {
                    "experiment_directory": "data/studies/example/experiments/"
                    + self.profile.experiment_id,
                    "git_timeout_seconds": STORAGE.git_timeout_seconds,
                },
            }
        )
        (self.root / "infrastructure.json").write_bytes(raw)
        deployment = replace(
            DEPLOYMENT,
            infrastructure_path=self.root / "infrastructure.json",
            infrastructure_sha256=digest(raw),
            profile_blob=self.profile.profile_blob,
            credential_ref=self.profile.validators[0].provider.credential_ref,
        )
        _, configuration, _ = ExperimentManifestService.load_infrastructure(
            deployment, reviewed_revision="a" * 64
        )
        context = ExecutionContext(IDENTITY, configuration, "a" * 64, deployment, RUNTIME)
        # Composition does not contact the remote or authorize inference.
        store = configured_store(experiment=self.experiment, context=context)
        owner = compose_auditor(store, context=context, experiment=self.experiment)
        self.assertIs(owner.store, store)
        other = replace(self.experiment, profile=replace(self.profile, profile_blob="f" * 64))
        with self.assertRaisesRegex(ValidationError, "execution_storage_profile"):
            compose_auditor(store, context=context, experiment=other)
        _, attempts = self.experiment.build_receipt_contexts()
        identity = attempts[0]["identity"]
        store.checks.identity(identity)
        for key in ("request_sha256", "payload_sha256", "source_sha256", "tasks_sha256"):
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(ValidationError, "journal_profile_request"),
            ):
                store.checks.identity(dict(identity, **{key: "0" * 64}))
        with self.assertRaisesRegex(ValidationError, "result_schema"):
            store.checks.result({"mode": "mock"}, {}, "a" * 64)
