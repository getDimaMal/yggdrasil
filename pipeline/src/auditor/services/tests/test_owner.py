import json
import tempfile
import unittest
from auditor.tests.fixtures import receipt_contexts
from auditor.models.integrity import digest
from auditor.models.integrity import ValidationError


class TestComposeJournal(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        from auditor.tests.profile_fixture import ProfileFixture

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = ProfileFixture(self.root)
        self.entry = self.fixture.entry
        self.experiment = self.fixture.experiment
        self.profile = self.experiment.profile

    def test_rejects_other_journal(self):
        from dataclasses import replace
        from auditor.models.context import ExecutionContext
        from auditor.services.owner import compose_journal, journal_checks
        from auditor.tests.fixtures import STORAGE, IDENTITY, DEPLOYMENT, RUNTIME
        with self.assertRaisesRegex(ValidationError, "execution_identity_missing"):
            journal_checks(self.experiment)
        with self.assertRaisesRegex(ValidationError, "execution_storage_profile"):
            compose_journal(configuration=STORAGE, experiment=self.experiment)
        bound = replace(STORAGE, profile_blob=self.profile.profile_blob)
        with self.assertRaisesRegex(ValidationError, "execution_context_missing"):
            compose_journal(configuration=bound, experiment=self.experiment)
        context = ExecutionContext(IDENTITY, bound, "a"*64, DEPLOYMENT, RUNTIME)
        # Merely editing a configuration object cannot replace the independent pin.
        with self.assertRaisesRegex(ValidationError, "execution_storage_binding"):
            compose_journal(configuration=bound, context=context, experiment=self.experiment)

    def test_binds_profile_and_independent_review(self):
        from dataclasses import replace
        from auditor.models.context import ExecutionContext
        from auditor.models.integrity import encode
        from auditor.services.owner import compose_journal
        from auditor.controllers.owner import OwnerController
        from auditor.tests.fixtures import STORAGE, IDENTITY, DEPLOYMENT, RUNTIME
        from dataclasses import asdict
        raw = encode({"schema": "experiment-infrastructure", "version": 2,
            "profile_blob": self.profile.profile_blob, "workflow": asdict(IDENTITY),
            "runtime": asdict(RUNTIME),
            "journal": {"remote": STORAGE.remote, "ref": "refs/heads/reviewed-profile", "genesis": "b"*64,
                        "git_timeout_seconds": STORAGE.git_timeout_seconds}})
        (self.root / "infrastructure.json").write_bytes(raw)
        deployment = replace(DEPLOYMENT, infrastructure_path=self.root / "infrastructure.json",
            infrastructure_sha256=digest(raw), profile_blob=self.profile.profile_blob,
            credential_ref=self.profile.validators[0].provider.credential_ref)
        configuration = replace(STORAGE, ref="refs/heads/reviewed-profile",
            genesis="b"*64, profile_blob=self.profile.profile_blob)
        context = ExecutionContext(IDENTITY, configuration, "a"*64, deployment, RUNTIME)
        # Composition does not contact the remote or authorize inference.
        store = compose_journal(configuration=configuration, experiment=self.experiment, context=context)
        owner = OwnerController(store, context=context, experiment=self.experiment)
        self.assertIs(owner.store, store)
        other = replace(self.experiment, profile=replace(self.profile, profile_blob="f"*64))
        with self.assertRaisesRegex(ValidationError, "execution_storage_profile"):
            OwnerController(store, context=context, experiment=other)
        _, attempts = self.experiment.receipt_contexts()
        identity = attempts[0]["identity"]
        store.checks.identity(identity)
        for key in ("request_sha256", "payload_sha256", "source_sha256", "tasks_sha256"):
            with self.subTest(key=key), self.assertRaisesRegex(ValidationError, "journal_profile_request"):
                store.checks.identity(dict(identity, **{key: "0"*64}))
        with self.assertRaisesRegex(ValidationError, "result_schema"):
            store.checks.result({"mode": "mock"}, {}, "a"*64)
