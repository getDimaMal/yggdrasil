"""Offline candidate validation using synthetic inputs only."""
from dataclasses import asdict, replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from auditor.models.integrity import ValidationError, digest, encode
from auditor.models.context import ExecutionTrust
from auditor.tests.fixtures import IDENTITY, RUNTIME
from auditor.tests.profile_fixture import ProfileFixture
from validate_alignment import validate


class TestValidate(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.owner = "data/studies/example/experiments/offline-profile-fixture"
        fixture = ProfileFixture(self.root, task_count=4, directory=self.owner)
        profile = fixture.experiment.profile
        workflow = self.root / IDENTITY.workflow_path
        workflow.parent.mkdir(parents=True)
        workflow.write_text("name: Fixture workflow\n")
        raw = encode({"schema": "experiment-infrastructure", "version": 3,
            "profile_blob": profile.profile_blob, "workflow": asdict(IDENTITY),
            "journal": {"experiment_directory": self.owner, "git_timeout_seconds": 45},
            "runtime": asdict(RUNTIME)})
        path = self.root / self.owner / "infrastructure.json"
        path.write_bytes(raw)
        self.trust = ExecutionTrust(path, digest(raw), profile.profile_blob,
                                   profile.validators[0].provider.credential_ref)
        # A registered checkout must admit its one new, independently pinned owner.
        (self.root / "data/manifest.json").write_text('{"generated":[],"evidence_objects":[]}')

    def validate_candidate(self, trust=None):
        return validate(self.owner + '/profile.json', repository_root=self.root,
                        deployment=trust or self.trust, reviewed_revision="b" * 64)

    def test_reports_metadata_without_journal_access_or_authority(self):
        with patch("auditor.storage.journal.GitJournal._run_git",
                   side_effect=AssertionError("journal access")):
            result = self.validate_candidate()
        self.assertEqual(result["task_count"], 4)
        self.assertEqual(result["request_count"], 12)
        self.assertEqual(result["workflow_id"], IDENTITY.workflow_id)
        self.assertEqual(result["provider_calls"], 0)
        self.assertEqual(result["production_journal_writes"], 0)
        self.assertIs(result["execution_authorized"], False)

    def test_rejects_mismatched_pin(self):
        with self.assertRaisesRegex(ValidationError, "infrastructure_digest"):
            self.validate_candidate(replace(self.trust, infrastructure_sha256="0" * 64))

    def test_requires_workflow_and_no_activation(self):
        activation = self.root / IDENTITY.activation_path
        activation.parent.mkdir(parents=True, exist_ok=True)
        activation.write_text("{}")
        with self.assertRaisesRegex(ValidationError, "candidate_activation"):
            self.validate_candidate()
        activation.unlink()
        (self.root / IDENTITY.workflow_path).unlink()
        with self.assertRaisesRegex(ValidationError, "candidate_workflow"):
            self.validate_candidate()


if __name__ == "__main__":
    unittest.main()
