"""Catalog changes must not modify historical research identities."""
import json
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

from auditor.models.contracts import ValidationError
from auditor.config.loaders import PROVIDERS_CONFIG, load_reviewed_providers, _load_validator_snapshot
from auditor.adapters.catalog import check_destination, credential_names
from auditor.adapters.catalog import (CONFIG, configured_validator, load_catalog,
    resolve_validator, _read_config, load_active_catalog)
from auditor.tests.support.experiment import (HISTORICAL_CONFIG,
    HISTORICAL_CONFIG_BLOB, historical_validators, pilot_validators,
    PROTOCOL, prepare_synthetic, frozen_receipt_views, load_frozen_preparation)
from auditor.tests.support.deployment import pilot_store
from auditor.controllers.composition import historical_experiment
from auditor.tests.support.academic_live import AcademicLiveFixture


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.providers = json.loads((CONFIG / "providers.json").read_bytes())
        self.models = json.loads((CONFIG / "models.json").read_bytes())
        self.catalog = load_active_catalog()

    def test_current_catalog_and_historical_cohorts_are_distinct(self):
        self.assertEqual(set(self.catalog[0]), {"groq"})
        self.assertEqual(tuple(pilot_validators()),
                         ("groq", "groq_qwen", "groq_oss20"))
        self.assertEqual(historical_validators(), pilot_validators())
        self.assertEqual(len(historical_validators()), 3)
        for v in pilot_validators().values():
            self.assertEqual(v, configured_validator(validator_id=v.id,
                model_id=v.model.id, protocol_id=v.protocol_id, max_output=v.max_output, catalog=self.catalog))
        with self.assertRaises(ValidationError):
            configured_validator(validator_id="old", model_id="unknown-model",
                                 protocol_id=PROTOCOL, max_output=2048, catalog=self.catalog)

    def test_model_addition_is_data_only_and_does_not_change_old_requests(self):
        before = {n: prepare_synthetic(n).identity for n in historical_validators()}
        self.models["fixture-new"] = {"provider_id": "groq", "model_name": "test/model"}
        providers, models = load_catalog(self.providers, self.models)
        v = configured_validator(validator_id="new", model_id="fixture-new",
                                 protocol_id="new-protocol", max_output=500, catalog=(providers, models))
        self.assertEqual(v.model.name, "test/model")
        self.assertIs(v.provider, providers["groq"])
        self.assertEqual(v.protocol_id, "new-protocol")
        self.assertEqual(v.max_output, 500)
        self.assertEqual(before, {n: prepare_synthetic(n).identity
                                 for n in historical_validators()})
        # A catalog entry alone cannot execute the frozen pilot.
        with self.assertRaises(ValidationError):
            prepare_synthetic("new")
        with self.assertRaises(FrozenInstanceError):
            v.provider.endpoint = "https://invalid.example"
        with self.assertRaises(TypeError):
            self.catalog[1]["new"] = v.model

    def test_reject_invalid_provider_destination_and_secret_name(self):
        for field, value in (("endpoint", "https://invalid.example"),
                             ("key_name", "OTHER_API_KEY"),
                             ("endpoint", "http://api.groq.com/openai/v1/chat/completions")):
            with self.subTest(field=field,value=value), self.assertRaisesRegex(ValidationError,"config_provider"):
                load_catalog({"groq": dict(self.providers["groq"], **{field:value})}, self.models)
        with self.assertRaisesRegex(ValidationError, "config_provider"):
            load_catalog({"unknown": self.providers["groq"]}, {})

    def test_provider_pin_rejects_modified_file_and_preserves_history(self):
        before = frozen_receipt_views()
        provider = self.catalog[0]["groq"]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "providers.json"
            original = PROVIDERS_CONFIG.read_bytes()
            path.write_bytes(original)
            with patch("auditor.config.loaders.PROVIDERS_CONFIG", path):
                self.assertEqual(load_reviewed_providers(), self.providers)
                self.assertEqual(credential_names(), ("GROQ_API_KEY",))
                check_destination(provider)
                for modified in (original + b" ", json.dumps({
                        "groq": dict(self.providers["groq"], endpoint="https://invalid.example")
                        }).encode()):
                    path.write_bytes(modified)
                    for operation in (load_reviewed_providers, credential_names,
                                      lambda: check_destination(provider),
                                      lambda: load_catalog(self.providers, self.models)):
                        with self.assertRaisesRegex(ValidationError, "provider_config_digest"):
                            operation()
                    self.assertEqual(historical_experiment().frozen_receipt_views(), before)
                path.unlink()
                with self.assertRaisesRegex(ValidationError, "config_read"):
                    check_destination(provider)

    def test_reject_unknown_provider_duplicate_model_and_invalid_validator(self):
        with self.assertRaisesRegex(ValidationError, "config_model"):
            load_catalog(self.providers, {"new": {"provider_id":"unknown","model_name":"test/model"}})
        with self.assertRaisesRegex(ValidationError, "config_duplicate_model"):
            load_catalog(self.providers, {**self.models, "duplicate": self.models["gpt-oss-120b"]})
        for cap in (0, -1, True, 32769):
            with self.assertRaisesRegex(ValidationError, "config_validator"):
                resolve_validator(*self.catalog, validator_id="v", model_id="gpt-oss-120b",
                                  protocol_id=PROTOCOL, max_output=cap)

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

        legacy = load(snapshot)
        current = dict(snapshot, schema="validator-config-snapshot", version=1)
        self.assertEqual(load(current), legacy)
        for version in (0, 2, True, "1", None):
            with self.subTest(version=version), self.assertRaisesRegex(
                    ValidationError, "historical_config_schema"):
                load(dict(current, version=version))
        with self.assertRaisesRegex(ValidationError, "historical_config_schema"):
            load(dict(snapshot, version=1))
        with self.assertRaisesRegex(ValidationError, "historical_config_schema"):
            load(dict(current, schema="unknown"))

    def test_history_and_receipts_ignore_missing_or_corrupt_active_catalog(self):
        before = frozen_receipt_views()
        manifest = load_frozen_preparation()
        fixture = AcademicLiveFixture()
        bundle = fixture.observed()
        expected = pilot_store()._validate_result(bundle, fixture.batch, fixture.head)
        with tempfile.TemporaryDirectory() as d:
            catalog = Path(d)
            with patch("auditor.adapters.catalog.CONFIG", catalog):
                for corrupt in (False, True):
                    if corrupt:
                        (catalog / "providers.json").write_text("{bad json")
                        (catalog / "models.json").write_text("[]")
                    with self.assertRaises(ValidationError):
                        load_active_catalog()
                    self.assertEqual(historical_experiment().frozen_receipt_views(), before)
                    self.assertEqual(load_frozen_preparation(), manifest)
                    self.assertEqual(pilot_store()._validate_result(
                        bundle, fixture.batch, fixture.head), expected)
