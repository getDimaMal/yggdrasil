import unittest

from features.auditor.auditor_utils import ValidationError
from features.auditor.models.catalog_model import parse_catalog, resolve_validator
from features.auditor.tests.fixtures import EXPERIMENT, MODELS, PROTOCOL, PROVIDERS


class TestParseCatalog(unittest.TestCase):
    def test_resolves_models_without_deployment_catalog(self):
        before = EXPERIMENT.build_receipt_contexts()
        providers, models = parse_catalog(PROVIDERS, MODELS)
        new = dict(MODELS, added={"provider_id": "provider-a", "model_name": "fixture/added"})
        p, m = parse_catalog(PROVIDERS, new)
        validator = resolve_validator(
            p,
            m,
            validator_id="added",
            model_id="added",
            protocol_id="fixture",
            max_output_tokens=500,
            reasoning_effort="low",
        )
        self.assertEqual(validator.model.name, "fixture/added")
        self.assertEqual(validator.provider, providers["provider-a"])
        self.assertNotIn("added", models)
        self.assertEqual(EXPERIMENT.build_receipt_contexts(), before)
        with self.assertRaises(TypeError):
            models["added"] = validator.model

    def test_rejects_invalid_provider_structure(self):
        for key, value in (
            ("endpoint", "http://invalid.example"),
            ("endpoint", "https://user@invalid.example"),
            ("credential_ref", "bad name"),
            ("wire_protocol", "unknown"),
        ):
            with self.subTest(key=key), self.assertRaisesRegex(ValidationError, "config_provider"):
                parse_catalog(
                    dict(
                        PROVIDERS, **{"provider-a": dict(PROVIDERS["provider-a"], **{key: value})}
                    ),
                    MODELS,
                )


class TestResolveValidator(unittest.TestCase):
    def test_rejects_invalid_model_and_validator_contracts(self):
        for new in ({"provider_id": "unknown", "model_name": "fixture/new"}, MODELS["model-a"]):
            with self.assertRaises(ValidationError):
                parse_catalog(PROVIDERS, dict(MODELS, added=new))
        providers, models = parse_catalog(PROVIDERS, MODELS)
        for cap in (0, -1, True, 32769):
            with self.assertRaises(ValidationError):
                resolve_validator(
                    providers,
                    models,
                    validator_id="v",
                    model_id="model-a",
                    protocol_id=PROTOCOL,
                    max_output_tokens=cap,
                    reasoning_effort="low",
                )
