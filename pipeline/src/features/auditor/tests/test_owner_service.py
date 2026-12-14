import tempfile
import unittest

from features.auditor.auditor_utils import ValidationError, digest


class TestComposeJournal(unittest.TestCase):
    def setUp(self):
        from pathlib import Path

        from features.auditor.tests.profile_fixture import ProfileFixture

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = ProfileFixture(self.root)
        self.entry = self.fixture.entry
        self.experiment = self.fixture.experiment
        self.profile = self.experiment.profile

    def test_rejects_other_journal(self):
        from dataclasses import replace

        from features.auditor.models.context import ExecutionContext
        from features.auditor.tests.fixtures import DEPLOYMENT, IDENTITY, RUNTIME, STORAGE
        from pipeline_composition import compose_journal, journal_checks

        with self.assertRaisesRegex(ValidationError, "execution_identity_missing"):
            journal_checks(self.experiment)
        with self.assertRaisesRegex(ValidationError, "execution_storage_profile"):
            compose_journal(
                context=ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME),
                experiment=self.experiment,
            )
        bound = replace(STORAGE, profile_blob=self.profile.profile_blob)
        with self.assertRaisesRegex(ValidationError, "execution_context_missing"):
            compose_journal(experiment=self.experiment)
        # Merely editing a configuration object cannot replace the independent pin.
        with self.assertRaisesRegex(ValidationError, "execution_storage_binding"):
            ExecutionContext(IDENTITY, bound, "a" * 64, DEPLOYMENT, RUNTIME)

    def test_binds_profile_and_independent_review(self):
        from dataclasses import asdict, replace

        from features.auditor.auditor_utils import encode
        from features.auditor.models.context import ExecutionContext
        from features.auditor.tests.fixtures import DEPLOYMENT, IDENTITY, RUNTIME, STORAGE
        from owner_controller import OwnerController
        from pipeline_composition import compose_journal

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
        from features.auditor.experiment import ExperimentManifestService

        _, configuration, _ = ExperimentManifestService.load_infrastructure(
            deployment, reviewed_revision="a" * 64
        )
        context = ExecutionContext(IDENTITY, configuration, "a" * 64, deployment, RUNTIME)
        # Composition does not contact the remote or authorize inference.
        store = compose_journal(experiment=self.experiment, context=context)
        owner = OwnerController(store, context=context, experiment=self.experiment)
        self.assertIs(owner.store, store)
        other = replace(self.experiment, profile=replace(self.profile, profile_blob="f" * 64))
        with self.assertRaisesRegex(ValidationError, "execution_storage_profile"):
            OwnerController(store, context=context, experiment=other)
        _, attempts = self.experiment.receipt_contexts()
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
