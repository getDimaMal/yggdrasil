import copy
import json
import tempfile
import unittest
from unittest.mock import patch

from auditor.tests.support.experiment import load_frozen_preparation, verify_reconstruction, RESERVED_TOKENS
from auditor.tests.support.experiment import (frozen_receipt_views, profile_checkout,
    PROFILE, PROFILE_PATH, PROFILE_BLOB)
from auditor.config.loaders import load_experiment_profile
from auditor.models.integrity import digest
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
            root = profile_checkout(directory)
            path = root / PROFILE["evidence"]["preparation"]["path"]
            path.write_bytes(path.read_bytes() + b" ")
            with patch("auditor.controllers.composition.ROOT", root):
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
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            evidence = root / PROFILE["evidence"]["preparation"]["path"]
            original = evidence.read_bytes()
            evidence.unlink()
            with patch("auditor.controllers.composition.ROOT", root):
                with self.assertRaisesRegex(ValidationError, "academic_evidence_digest"):
                    historical_experiment()
                evidence.write_bytes(original)
                snapshot = root / PROFILE["inputs"]["validator_snapshot"]["path"]
                snapshot.write_bytes(snapshot.read_bytes() + b" ")
                with self.assertRaisesRegex(ValidationError, "historical_config_digest"):
                    historical_experiment()

    def test_profile_pin_is_independent_of_subordinate_hashes(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            path = root / PROFILE_PATH
            doc = json.loads(path.read_bytes())
            doc["execution_policy"]["spacing_seconds"] += 1
            path.write_text(json.dumps(doc))
            with patch("auditor.controllers.composition.ROOT", root):
                with self.assertRaisesRegex(ValidationError, "profile_digest"):
                    historical_experiment()

    def test_profile_schema_and_version_are_explicit(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            path = root / PROFILE_PATH
            doc = json.loads(path.read_bytes())
            self.assertEqual(doc["schema"], "experiment-profile")
            self.assertEqual(doc["version"], 1)
            for changes in ({"schema": "unknown"}, {"version": 2},
                            {"version": True}, {"version": "1"}):
                raw = json.dumps(dict(doc, **changes)).encode()
                path.write_bytes(raw)
                pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
                with self.subTest(changes=changes), self.assertRaisesRegex(
                        ValidationError, "profile_schema"):
                    load_experiment_profile(PROFILE_PATH, expected_blob=pin,
                                            repository_root=root)

    def test_explicit_profile_selection_and_safe_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            path = root / PROFILE_PATH
            profile = load_experiment_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB,
                                              repository_root=root)
            self.assertEqual(profile, historical_experiment().profile)
            doc = json.loads(path.read_bytes())
            doc["experiment_id"] = "offline-fixture"
            raw = json.dumps(doc).encode()
            path.write_bytes(raw)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            other = load_experiment_profile(PROFILE_PATH, expected_blob=pin,
                                            repository_root=root)
            self.assertEqual(other.experiment_id, "offline-fixture")
            self.assertEqual(other.selected_tasks_bytes, profile.selected_tasks_bytes)
            doc["inputs"]["tasks"]["path"] = "data/../outside.json"
            raw = json.dumps(doc).encode()
            path.write_bytes(raw)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.assertRaisesRegex(ValidationError, "profile_path"):
                load_experiment_profile(PROFILE_PATH, expected_blob=pin,
                                        repository_root=root)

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
