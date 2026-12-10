"""Catalog changes must not modify historical research identities."""
import json
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

from auditor.adapters import (
    CONFIG, HISTORICAL_CONFIG, HISTORICAL_CONFIG_BLOB, HISTORICAL_VALIDATORS,
    LEGACY_VALIDATORS, PILOT_VALIDATORS, MODELS, PROVIDERS, PROTOCOL,
    ValidationError, configured_validator, load_catalog, resolve_validator,
    prepare_synthetic, _read_config,
)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.providers = json.loads((CONFIG / "providers.json").read_bytes())
        self.models = json.loads((CONFIG / "models.json").read_bytes())

    def test_current_catalog_and_historical_cohorts_are_distinct(self):
        self.assertEqual(set(PROVIDERS), {"groq"})
        self.assertNotIn("openrouter", PROVIDERS)
        self.assertEqual(tuple(LEGACY_VALIDATORS),
                         ("groq", "openrouter_nemotron", "openrouter_muse"))
        self.assertEqual(tuple(PILOT_VALIDATORS),
                         ("groq", "groq_qwen", "groq_oss20"))
        self.assertEqual(len(HISTORICAL_VALIDATORS), 5)
        for v in PILOT_VALIDATORS.values():
            self.assertEqual(v, configured_validator(validator_id=v.id,
                model_id=v.model.id, protocol_id=v.protocol_id, max_output=v.max_output))
        with self.assertRaises(ValidationError):
            configured_validator(validator_id="old", model_id="nemotron",
                                 protocol_id=PROTOCOL, max_output=2048)

    def test_model_addition_is_data_only_and_does_not_change_old_requests(self):
        before = {n: prepare_synthetic(n).identity for n in HISTORICAL_VALIDATORS}
        self.models["fixture-new"] = {"provider_id": "groq", "model_name": "test/model"}
        providers, models = load_catalog(self.providers, self.models)
        with patch("auditor.adapters.PROVIDERS", providers), patch("auditor.adapters.MODELS", models):
            v = configured_validator(validator_id="new", model_id="fixture-new",
                                     protocol_id="new-protocol", max_output=500)
            self.assertEqual(v.model.name, "test/model")
            self.assertIs(v.provider, providers["groq"])
            self.assertEqual(v.protocol_id, "new-protocol")
            self.assertEqual(v.max_output, 500)
            self.assertEqual(before, {n: prepare_synthetic(n).identity
                                     for n in HISTORICAL_VALIDATORS})
            # A catalog entry alone cannot execute the frozen pilot.
            with self.assertRaises(ValidationError):
                prepare_synthetic("new")
        with self.assertRaises(FrozenInstanceError):
            v.provider.endpoint = "https://invalid.example"
        with self.assertRaises(TypeError):
            MODELS["new"] = v.model

    def test_reject_invalid_provider_destination_and_secret_name(self):
        for field, value in (("endpoint", "https://invalid.example"),
                             ("key_name", "OTHER_API_KEY"),
                             ("endpoint", "http://api.groq.com/openai/v1/chat/completions")):
            with self.subTest(field=field,value=value), self.assertRaisesRegex(ValidationError,"config_provider"):
                load_catalog({"groq": dict(self.providers["groq"], **{field:value})}, self.models)
        with self.assertRaisesRegex(ValidationError, "config_provider"):
            load_catalog({"unknown": self.providers["groq"]}, {})

    def test_reject_unknown_provider_duplicate_model_and_invalid_validator(self):
        with self.assertRaisesRegex(ValidationError, "config_model"):
            load_catalog(self.providers, {"new": {"provider_id":"unknown","model_name":"test/model"}})
        with self.assertRaisesRegex(ValidationError, "config_duplicate_model"):
            load_catalog(self.providers, {**self.models, "duplicate": self.models["gpt-oss-120b"]})
        for cap in (0, -1, True, 32769):
            with self.assertRaisesRegex(ValidationError, "config_validator"):
                resolve_validator(PROVIDERS, MODELS, validator_id="v", model_id="gpt-oss-120b",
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
