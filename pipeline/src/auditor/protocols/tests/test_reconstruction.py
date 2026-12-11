import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from auditor.tests.support.experiment import load_frozen_preparation, verify_reconstruction, EVIDENCE, RESERVED_TOKENS
from auditor.tests.support.experiment import frozen_receipt_views
from auditor.models.contracts import ValidationError
from auditor.controllers.composition import historical_experiment

class AcademicPlanTests(unittest.TestCase):
    def test_pinned_manifest(self):
        report = load_frozen_preparation()
        self.assertEqual(len(report["new_requests"]), 8)
        self.assertEqual(sum(r["reserved_tokens"] for r in report["new_requests"]), RESERVED_TOKENS)
        self.assertEqual(verify_reconstruction(report), report)
        self.assertFalse(report["execution_authorized"])

    def test_modified_evidence_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "changed.json"
            path.write_bytes(EVIDENCE.read_bytes() + b" ")
            with patch("auditor.config.loaders.EVIDENCE", path):
                with self.assertRaisesRegex(ValidationError, "academic_evidence_digest"):
                    historical_experiment()

    def test_changed_reconstruction_rejected(self):
        for field in ("request_sha256", "reserved_tokens", "payload_sha256"):
            report = copy.deepcopy(load_frozen_preparation())
            report["new_requests"][0][field] = "changed"
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValidationError, "academic_reconstruction_mismatch"):
                    verify_reconstruction(report)


class AcademicReceiptTests(unittest.TestCase):
    def test_exact_frozen_metadata(self):
        views,attempts=frozen_receipt_views()
        self.assertEqual(len(views),8)
        self.assertEqual(sum(a["reserved_tokens"] for a in attempts),RESERVED_TOKENS)
        for a in attempts:
            p=views[a["identity"]["request_sha256"]]
            self.assertEqual(p.identity,a["identity"])
            self.assertTrue(set(p.primary_ids)<=set(p.evidence_ids))
            self.assertFalse(hasattr(p,"body"))


class ProfileIntegrityTests(unittest.TestCase):
    def test_missing_and_modified_profile_inputs_fail_closed(self):
        from auditor.config import loaders
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "missing.json"
            with patch.object(loaders, "EVIDENCE", path):
                with self.assertRaisesRegex(ValidationError, "academic_evidence_digest"):
                    historical_experiment()
            path.write_bytes(loaders.VALIDATOR_CONFIG.read_bytes() + b" ")
            with patch.object(loaders, "VALIDATOR_CONFIG", path):
                with self.assertRaisesRegex(ValidationError, "historical_config_digest"):
                    historical_experiment()

    def test_mismatched_profile_inputs_and_policy_are_rejected(self):
        from dataclasses import replace
        from auditor.services.experiment import Experiment
        experiment = historical_experiment()
        p = experiment.profile
        cases = (
            (dict(protocol_id="wrong"), "profile_validator_binding"),
            (dict(source_sha256="0"*64), "academic_evidence_scope"),
            (dict(task_sha256="0"*64), "profile_task_digest"),
            (dict(validators=p.validators[:-1]), "profile_validator_binding"),
            (dict(preparation_bytes=p.preparation_bytes + b" "), "profile_evidence_digest"),
            (dict(history_bytes=p.history_bytes + b" "), "profile_evidence_digest"),
            (dict(policy=replace(p.policy, minute_tokens=p.policy.minute_tokens+1)), "academic_evidence_scope"),
            (dict(source_version="other"), "profile_source_version"),
        )
        for changes, error in cases:
            with self.subTest(changes=list(changes)), self.assertRaisesRegex(ValidationError, error):
                Experiment(replace(p, **changes), experiment.method)

    def test_explicit_source_reader_uses_pinned_version_and_url(self):
        experiment = historical_experiment()
        profile = experiment.profile
        def reader(consume, sha, *, url):
            self.assertEqual(sha, profile.source_sha256)
            self.assertEqual(url, profile.source_url)
            # Missing source descriptors must fail before any request is built.
        with patch("common.RELEASE", "unrelated-release"), self.assertRaisesRegex(ValidationError, "source_missing"):
            experiment.reconstruct(reader, lambda node, props, **kw: self.fail("unexpected record"))
