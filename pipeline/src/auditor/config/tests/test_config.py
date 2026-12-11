"""Catalog changes must not modify historical research identities."""
import copy
import json
import tempfile
import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

from auditor.models.contracts import ValidationError
from auditor.config.loaders import (load_reviewed_providers, _load_validator_snapshot,
    decode_historical_validator_snapshot)
from auditor.adapters.catalog import check_destination, credential_names
from auditor.adapters.catalog import (configured_validator, load_catalog,
    resolve_validator, load_active_catalog)
from auditor.config.loaders import _read_config, load_reviewed_storage
from auditor.tests.fixtures import (HISTORICAL_CONFIG,
    HISTORICAL_CONFIG_BLOB, historical_validators, pilot_validators,
    PROTOCOL, prepare_synthetic, frozen_receipt_views, load_frozen_preparation)
from auditor.tests.fixtures import pilot_store
from validate_research import historical_experiment
from auditor.tests.fixtures import AcademicLiveFixture
from auditor.tests.fixtures import PROVIDERS, MODELS, reviewed_catalog, DEPLOYMENT, STORAGE


class ProductionCatalogTests(unittest.TestCase):
    def test_current_catalog_contract(self):
        providers, models = load_active_catalog(DEPLOYMENT)
        reviewed = load_reviewed_providers(DEPLOYMENT)
        self.assertEqual(set(providers), set(reviewed))
        self.assertEqual(credential_names(DEPLOYMENT),
                         tuple(row["key_name"] for row in reviewed.values()))
        for ident, provider in providers.items():
            self.assertEqual(provider.endpoint, reviewed[ident]["endpoint"])
            self.assertEqual(provider.key_name, reviewed[ident]["key_name"])
            check_destination(provider, deployment=DEPLOYMENT)
        for ident, model in models.items():
            self.assertIn(model.provider_id, providers)
            validator = configured_validator(validator_id="fixture", model_id=ident,
                protocol_id="fixture-protocol", max_output=500, catalog=(providers, models))
            self.assertEqual(validator.model, model)
            self.assertEqual(validator.provider, providers[model.provider_id])


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.providers = copy.deepcopy(PROVIDERS)
        self.models = copy.deepcopy(MODELS)
        self.deployment = self.enterContext(reviewed_catalog(self.providers, self.models))
        self.root = self.deployment.directory
        self.catalog = load_active_catalog(self.deployment)

    def test_current_catalog_and_historical_cohorts_are_distinct(self):
        self.assertEqual(set(self.catalog[0]), set(self.providers))
        self.assertEqual(tuple(pilot_validators()),
                         ("groq", "groq_qwen", "groq_oss20"))
        self.assertEqual(historical_validators(), pilot_validators())
        self.assertEqual(len(historical_validators()), 3)
        for ident, model in self.catalog[1].items():
            v = configured_validator(validator_id="fixture", model_id=ident,
                protocol_id="fixture-protocol", max_output=500, catalog=self.catalog)
            self.assertEqual(v.model, model)
            self.assertEqual(v.provider, self.catalog[0][model.provider_id])
        for v in pilot_validators().values():
            # Historical credentials are not automatically approved today.
            with self.assertRaisesRegex(ValidationError, "transport_provider"):
                check_destination(v.provider, deployment=self.deployment)
        with self.assertRaises(ValidationError):
            configured_validator(validator_id="old", model_id="unknown-model",
                                 protocol_id=PROTOCOL, max_output=2048, catalog=self.catalog)

    def test_model_addition_is_data_only_and_does_not_change_old_requests(self):
        before = {n: prepare_synthetic(n).identity for n in historical_validators()}
        self.models["fixture-new"] = {"provider_id": "provider-a", "model_name": "test/model"}
        providers, models = load_catalog(self.providers, self.models, deployment=self.deployment)
        v = configured_validator(validator_id="new", model_id="fixture-new",
                                 protocol_id="new-protocol", max_output=500, catalog=(providers, models))
        self.assertEqual(v.model.name, "test/model")
        self.assertIs(v.provider, providers["provider-a"])
        self.assertEqual(v.protocol_id, "new-protocol")
        self.assertEqual(v.max_output, 500)
        self.assertEqual(before, {n: prepare_synthetic(n).identity
                                 for n in historical_validators()})
        with self.assertRaises(ValidationError):
            prepare_synthetic("new")
        with self.assertRaises(FrozenInstanceError):
            v.provider.endpoint = "https://invalid.example"
        with self.assertRaises(TypeError):
            self.catalog[1]["new"] = v.model

    def test_reject_invalid_provider_destination_and_secret_name(self):
        for field, value in (("endpoint", "https://invalid.example"),
                             ("key_name", "OTHER_API_KEY"),
                             ("endpoint", "http://provider-a.example/v1/chat"),
                             ("wire_protocol", "unknown")):
            with self.subTest(field=field,value=value), self.assertRaisesRegex(ValidationError,"config_provider"):
                load_catalog({**self.providers, "provider-a": dict(
                    self.providers["provider-a"], **{field:value})}, self.models, deployment=self.deployment)
        with self.assertRaisesRegex(ValidationError, "config_provider"):
            load_catalog({"unknown": self.providers["provider-a"]}, {}, deployment=self.deployment)
        # HTTPS is a structural requirement even without a current allowlist.
        with self.assertRaisesRegex(ValidationError, "config_provider"):
            load_catalog({"provider-a": dict(self.providers["provider-a"],
                endpoint="http://provider-a.example/v1/chat")}, {}, historical=True)

    def test_provider_pin_rejects_modified_file_and_preserves_history(self):
        before = frozen_receipt_views()
        provider = self.catalog[0]["provider-a"]
        path = self.root / "providers.json"
        original = path.read_bytes()
        self.assertEqual(load_reviewed_providers(self.deployment), self.providers)
        self.assertEqual(credential_names(self.deployment), ("PROVIDER_A_API_KEY", "PROVIDER_B_SECRET"))
        check_destination(provider, deployment=self.deployment)
        for modified in (original + b" ", json.dumps({**self.providers,
                "provider-a": dict(self.providers["provider-a"], endpoint="https://invalid.example")
                }).encode()):
            path.write_bytes(modified)
            for operation in (lambda: load_reviewed_providers(self.deployment),
                              lambda: credential_names(self.deployment),
                              lambda: check_destination(provider, deployment=self.deployment),
                              lambda: load_catalog(self.providers, self.models, deployment=self.deployment)):
                with self.assertRaisesRegex(ValidationError, "provider_config_digest"):
                    operation()
            self.assertEqual(historical_experiment().frozen_receipt_views(), before)
        path.unlink()
        with self.assertRaisesRegex(ValidationError, "config_read"):
            check_destination(provider, deployment=self.deployment)

    def test_reviewed_destination_change_is_data_only(self):
        old = self.catalog[0]["provider-a"]
        changed = {"provider-a": dict(self.providers["provider-a"],
            endpoint="https://replacement.example/v3/chat", key_name="REPLACEMENT_SECRET")}
        models = {"model-a": self.models["model-a"]}
        before = frozen_receipt_views()
        with reviewed_catalog(changed, models) as deployment:
            providers, _ = load_active_catalog(deployment)
            check_destination(providers["provider-a"], deployment=deployment)
            self.assertEqual(credential_names(deployment), ("REPLACEMENT_SECRET",))
            for removed in (old, self.catalog[0]["provider-b"]):
                with self.assertRaisesRegex(ValidationError, "transport_provider"):
                    check_destination(removed, deployment=deployment)
            self.assertEqual(historical_experiment().frozen_receipt_views(), before)

    def test_reject_unknown_provider_duplicate_model_and_invalid_validator(self):
        with self.assertRaisesRegex(ValidationError, "config_model"):
            load_catalog(self.providers, {"new": {"provider_id":"unknown","model_name":"test/model"}}, deployment=self.deployment)
        with self.assertRaisesRegex(ValidationError, "config_duplicate_model"):
            load_catalog(self.providers, {**self.models, "duplicate": self.models["model-a"]}, deployment=self.deployment)
        for cap in (0, -1, True, 32769):
            with self.assertRaisesRegex(ValidationError, "config_validator"):
                resolve_validator(*self.catalog, validator_id="v", model_id="model-a",
                                  protocol_id="fixture-protocol", max_output=cap)


class DeploymentTrustTests(unittest.TestCase):
    def test_pins_are_independent_and_required(self):
        from auditor.models.context import DeploymentTrust
        with self.assertRaisesRegex(ValidationError, "deployment_trust"):
            load_active_catalog(None)
        with self.assertRaisesRegex(ValidationError, "deployment_trust"):
            DeploymentTrust(Path("relative"), "a"*64, "b"*64, "c"*64)
        with reviewed_catalog() as deployment:
            self.assertEqual(load_reviewed_storage(deployment), STORAGE)
            path = deployment.directory / "models.json"
            path.write_bytes(path.read_bytes() + b" ")
            with self.assertRaisesRegex(ValidationError, "model_config_digest"):
                load_active_catalog(deployment)
            path = deployment.directory / "storage.json"
            path.write_bytes(path.read_bytes() + b" ")
            with self.assertRaisesRegex(ValidationError, "storage_config_digest"):
                load_reviewed_storage(deployment)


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

    def test_history_and_receipts_ignore_missing_or_corrupt_active_catalog(self):
        before = frozen_receipt_views()
        manifest = load_frozen_preparation()
        fixture = AcademicLiveFixture()
        bundle = fixture.observed()
        expected = pilot_store()._validate_result(bundle, fixture.batch, fixture.head)
        with reviewed_catalog():
            self.assertEqual(historical_experiment().frozen_receipt_views(), before)
            self.assertEqual(load_frozen_preparation(), manifest)
            self.assertEqual(pilot_store()._validate_result(
                bundle, fixture.batch, fixture.head), expected)
        with tempfile.TemporaryDirectory() as d:
            catalog = Path(d)
            for corrupt in (False, True):
                if corrupt:
                    (catalog / "providers.json").write_text("{bad json")
                    (catalog / "models.json").write_text("[]")
                with self.assertRaises(ValidationError):
                    load_active_catalog(replace(DEPLOYMENT, directory=catalog))
                self.assertEqual(historical_experiment().frozen_receipt_views(), before)
                self.assertEqual(load_frozen_preparation(), manifest)
                self.assertEqual(pilot_store()._validate_result(
                    bundle, fixture.batch, fixture.head), expected)
