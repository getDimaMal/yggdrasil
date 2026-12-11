"""Manifest catalogs and external trust anchors are distinct."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from auditor.models.contracts import ValidationError
from auditor.config.loaders import (_read_config, _load_validator_snapshot,
    decode_historical_validator_snapshot, load_reviewed_storage)
from auditor.models.catalog import parse_catalog, resolve_validator
from auditor.models.context import DeploymentTrust
from auditor.services.authorization import require_reviewed_profile
from auditor.tests.fixtures import (HISTORICAL_CONFIG, HISTORICAL_CONFIG_BLOB,
    historical_validators, pilot_validators, PROTOCOL, prepare_synthetic,
    frozen_receipt_views, load_frozen_preparation, pilot_store,
    PROVIDERS, MODELS, DEPLOYMENT, STORAGE, AcademicLiveFixture)
from validate_research import historical_experiment


class CatalogTests(unittest.TestCase):
    def test_manifest_catalog_resolves_models_without_deployment_catalog(self):
        before = frozen_receipt_views()
        providers, models = parse_catalog(PROVIDERS, MODELS)
        new = dict(MODELS, added={"provider_id": "provider-a", "model_name": "fixture/added"})
        p, m = parse_catalog(PROVIDERS, new)
        validator = resolve_validator(p, m, validator_id="added", model_id="added",
                                      protocol_id="fixture", max_output=500)
        self.assertEqual(validator.model.name, "fixture/added")
        self.assertEqual(validator.provider, providers["provider-a"])
        self.assertNotIn("added", models)
        self.assertEqual(frozen_receipt_views(), before)
        with self.assertRaises(TypeError):
            models["added"] = validator.model

    def test_provider_structure_and_wire_protocol(self):
        for key, value in (("endpoint", "http://invalid.example"),
                           ("endpoint", "https://user@invalid.example"),
                           ("key_name", "bad name"), ("wire_protocol", "unknown")):
            with self.subTest(key=key), self.assertRaisesRegex(ValidationError, "config_provider"):
                parse_catalog(dict(PROVIDERS, **{"provider-a": dict(PROVIDERS["provider-a"], **{key:value})}), MODELS)

    def test_models_and_validators_reject_invalid_contracts(self):
        for new in ({"provider_id": "unknown", "model_name": "fixture/new"},
                    MODELS["model-a"]):
            with self.assertRaises(ValidationError):
                parse_catalog(PROVIDERS, dict(MODELS, added=new))
        providers, models = parse_catalog(PROVIDERS, MODELS)
        for cap in (0, -1, True, 32769):
            with self.assertRaises(ValidationError):
                resolve_validator(providers, models, validator_id="v", model_id="model-a",
                                  protocol_id=PROTOCOL, max_output=cap)


class DeploymentTrustTests(unittest.TestCase):
    def test_profile_and_secret_reference_require_external_review(self):
        experiment = historical_experiment()
        require_reviewed_profile(experiment, DEPLOYMENT)
        for changes, error in (({"profile_blob": "0"*64}, "execution_profile_pin"),
                               ({"credential_ref": "OTHER_API_KEY"}, "execution_credential_binding")):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValidationError, error):
                require_reviewed_profile(experiment, replace(DEPLOYMENT, **changes))
        with self.assertRaisesRegex(ValidationError, "deployment_trust"):
            require_reviewed_profile(experiment, None)
        with self.assertRaisesRegex(ValidationError, "deployment_trust"):
            DeploymentTrust(Path("relative"), "a"*64, "b"*64, "SECRET")

    def test_storage_pin_is_independent(self):
        self.assertEqual(load_reviewed_storage(DEPLOYMENT), STORAGE)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "storage.json"
            path.write_bytes(DEPLOYMENT.storage_path.read_bytes() + b" ")
            with self.assertRaisesRegex(ValidationError, "storage_config_digest"):
                load_reviewed_storage(replace(DEPLOYMENT, storage_path=path))


class HistoricalCatalogTests(unittest.TestCase):
    def test_frozen_snapshot_digest_and_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.json"
            path.write_bytes(HISTORICAL_CONFIG.read_bytes() + b" ")
            with self.assertRaisesRegex(ValidationError, "historical_config_digest"):
                _read_config(path, expected_blob=HISTORICAL_CONFIG_BLOB)
            path.write_text('{"groq": {}, "groq": {}}')
            with self.assertRaisesRegex(ValidationError, "config_duplicate_key"):
                _read_config(path)

    def test_validator_snapshot_schema_compatibility(self):
        snapshot = json.loads(HISTORICAL_CONFIG.read_bytes())
        expected = tuple(historical_validators())

        def load(doc):
            return _load_validator_snapshot(doc, PROTOCOL, "pilot", expected, "groq")

        with self.assertRaisesRegex(ValidationError, "historical_config_schema"):
            load(snapshot)
        legacy = load(decode_historical_validator_snapshot(snapshot))
        current = decode_historical_validator_snapshot(snapshot)
        self.assertEqual(load(current), legacy)
        with self.assertRaisesRegex(ValidationError, "historical_config_schema"):
            decode_historical_validator_snapshot(dict(snapshot, version=1))
        for version in (0, 2, True, "1", None):
            with self.subTest(version=version), self.assertRaisesRegex(
                    ValidationError, "historical_config_schema"):
                load(dict(current, version=version))
        with self.assertRaisesRegex(ValidationError, "historical_config_schema"):
            load(dict(snapshot, version=1))
        with self.assertRaisesRegex(ValidationError, "historical_config_schema"):
            load(dict(current, schema="unknown"))

    def test_historical_receipts_depend_only_on_frozen_inputs(self):
        before = frozen_receipt_views()
        manifest = load_frozen_preparation()
        fixture = AcademicLiveFixture()
        bundle = fixture.observed()
        expected = pilot_store()._validate_result(bundle, fixture.batch, fixture.head)
        self.assertEqual(historical_experiment().frozen_receipt_views(), before)
        self.assertEqual(load_frozen_preparation(), manifest)
        self.assertEqual(pilot_store()._validate_result(bundle, fixture.batch, fixture.head), expected)
