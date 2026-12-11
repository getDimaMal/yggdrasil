import copy
import json
import tempfile
import unittest
from unittest.mock import patch

from auditor.tests.fixtures import load_frozen_preparation, verify_reconstruction, RESERVED_TOKENS
from auditor.tests.fixtures import (frozen_receipt_views, profile_checkout,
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
            (dict(historical=replace(p.historical, history_bytes=p.historical.history_bytes + b" ")), "profile_evidence_digest"),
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


class ProspectiveProfileTests(unittest.TestCase):
    def setUp(self):
        from auditor.controllers.composition import compose_experiment
        self.experiment = compose_experiment("wa-va-math-multi-agent-v2")
        self.profile = self.experiment.profile

    def test_profile_is_independent_of_completed_results(self):
        from pathlib import Path
        from shutil import copyfile
        from auditor.config.loaders import load_experiment_registry
        from auditor.controllers.composition import ROOT, compose_experiment
        from auditor.models.context import ExperimentProfile
        entry = load_experiment_registry()["experiments"][self.profile.experiment_id]
        doc = json.loads((ROOT / entry["profile"]).read_bytes())
        self.assertIs(type(self.profile), ExperimentProfile)
        self.assertIs(type(historical_experiment().profile), ExperimentProfile)
        self.assertNotIn("evidence", doc)
        self.assertIsNone(self.profile.historical)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for path in [entry["profile"], *(r["path"] for r in doc["inputs"].values())]:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                copyfile(ROOT / path, target)
            with patch("auditor.controllers.composition.ROOT", root):
                self.assertEqual(compose_experiment(self.profile.experiment_id), self.experiment)

    def test_all_twelve_requests_and_bounded_budget(self):
        from auditor.models.integrity import encode
        p = self.profile.policy
        report = self.experiment.load_frozen_preparation()
        views, attempts = self.experiment.frozen_receipt_views()
        self.assertEqual((len(views), len(attempts), p.max_requests), (12, 12, 12))
        self.assertEqual(sum(r["reserved_tokens"] for r in attempts), 65051)
        self.assertEqual(max(r["reserved_tokens"] for r in attempts), 5712)
        self.assertEqual(p.paid_budget, 0)
        self.assertEqual(report["descriptor_count"], 35)
        self.assertIs(report["execution_authorized"], False)
        historical = historical_experiment()
        original = historical.historical_preparation()
        self.assertEqual(set(views), {r["request_sha256"] for t in original["tasks"]
                                     for r in t["requests"]})
        self.assertEqual(self.profile.selected_tasks_bytes, historical.profile.selected_tasks_bytes)
        self.assertEqual(self.profile.protocol_bytes, historical.profile.protocol_bytes)
        self.assertEqual(len(historical.frozen_receipt_views()[0]), 8)
        altered = copy.deepcopy(report)
        altered["new_requests"][0]["request_sha256"] = "0"*64
        with self.assertRaisesRegex(ValidationError, "academic_reconstruction_mismatch"):
            self.experiment.verify_reconstruction(altered)

    def test_invalid_prospective_policy_and_request_metadata(self):
        from dataclasses import replace
        from auditor.models.integrity import encode
        from auditor.services.experiment import Experiment
        p = self.profile
        for changes in (dict(max_batch_seconds=1100), dict(spacing_seconds=1),
                        dict(max_requests=13), dict(reserved_tokens=65052),
                        dict(minute_tokens=4000), dict(paid_budget=1)):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                Experiment(replace(p, policy=replace(p.policy, **changes)), self.experiment.method)
        for field, value in (("reserved_tokens", True), ("request_bytes", 0),
                             ("payload_sha256", "invalid"), ("validator", "wrong")):
            report = self.experiment.load_frozen_preparation()
            report["new_requests"][0][field] = value
            raw = encode(report)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.subTest(field=field), self.assertRaises(ValidationError):
                Experiment(replace(p, preparation_bytes=raw, preparation_blob=pin),
                           self.experiment.method)

    def test_prospective_profile_cannot_authorize_or_bind_old_journal(self):
        from auditor.services.authorization import validate_approval
        from auditor.services.owner import pilot_store, store_checks
        from auditor.config.loaders import load_storage_configuration
        for call in (lambda: validate_approval({}, identity=None, experiment=self.experiment),
                     lambda: store_checks(self.experiment),
                     lambda: pilot_store(configuration=load_storage_configuration(),
                                         experiment=self.experiment)):
            with self.assertRaisesRegex(ValidationError, "prospective_execution_disabled"):
                call()

    def test_source_reconstruction_fails_on_missing_descriptors(self):
        with self.assertRaisesRegex(ValidationError, "source_missing"):
            self.experiment.reconstruct(lambda *a, **k: None, None)
        with self.assertRaisesRegex(ValidationError, "historical_evidence_required"):
            self.experiment.reconstruct_historical(
                lambda *a, **k: self.fail("historical reader invoked"), None)

    def test_current_profile_cannot_use_legacy_validator_schema(self):
        from pathlib import Path
        from shutil import copyfile
        from auditor.config.loaders import load_experiment_registry
        from auditor.controllers.composition import ROOT
        entry = load_experiment_registry()["experiments"][self.profile.experiment_id]
        doc = json.loads((ROOT / entry["profile"]).read_bytes())
        self.assertEqual(doc["version"], 2)
        snapshot = json.loads((ROOT / doc["inputs"]["validator_snapshot"]["path"]).read_bytes())
        self.assertEqual(snapshot["schema"], "validator-config-snapshot")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for ref in doc["inputs"].values():
                path = root / ref["path"]
                path.parent.mkdir(parents=True, exist_ok=True)
                copyfile(ROOT / ref["path"], path)
            doc["inputs"]["validator_snapshot"] = copy.deepcopy(PROFILE["inputs"]["validator_snapshot"])
            path = root / doc["inputs"]["validator_snapshot"]["path"]
            copyfile(ROOT / doc["inputs"]["validator_snapshot"]["path"], path)
            raw = json.dumps(doc).encode()
            profile_path = root / entry["profile"]
            profile_path.write_bytes(raw)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.assertRaisesRegex(ValidationError, "historical_config_schema"):
                load_experiment_profile(entry["profile"], expected_blob=pin, repository_root=root)

    def test_additional_current_profile_requires_only_data_and_registry(self):
        from pathlib import Path
        from shutil import copyfile
        from auditor.config.loaders import load_experiment_registry
        from auditor.controllers.composition import ROOT, compose_experiment
        from auditor.models.integrity import encode
        registry = load_experiment_registry()
        entry = registry["experiments"][self.profile.experiment_id]
        doc = json.loads((ROOT / entry["profile"]).read_bytes())
        ident = "third-experiment-fixture"
        doc["experiment_id"] = doc["preparation"]["experiment_id"] = ident

        def blob(raw):
            return digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for ref in doc["inputs"].values():
                target = root / ref["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                copyfile(ROOT / ref["path"], target)
            path = (root / entry["profile"]).with_name(ident + ".json")
            raw = encode(doc)
            path.write_bytes(raw)
            registry["experiments"][ident] = {
                "method": entry["method"], "profile": path.relative_to(root).as_posix(),
                "git_blob_sha256": blob(raw)}
            registry_path = root / "experiments.json"
            raw = encode(registry)
            registry_path.write_bytes(raw)
            with patch("auditor.controllers.composition.ROOT", root), \
                 patch("auditor.config.loaders.EXPERIMENTS_CONFIG", registry_path), \
                 patch("auditor.config.loaders.EXPERIMENTS_BLOB", blob(raw)):
                other = compose_experiment(ident)
                self.assertEqual(other.profile.experiment_id, ident)
                self.assertIsNone(other.profile.historical)
                self.assertEqual(other.frozen_receipt_views(), self.experiment.frozen_receipt_views())
