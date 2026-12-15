import json
import unittest
from dataclasses import replace

from features.auditor.auditor_utils import ValidationError, digest, encode
from features.auditor.models.catalog_model import parse_catalog, resolve_validator
from features.auditor.tests.fixtures import (
    DECISION,
    EXPERIMENT,
    MODELS,
    PROTOCOL,
    PROVIDERS,
    envelope,
    provider_wire_fixture,
)


class TestBuildRequest(unittest.TestCase):
    def test_respects_explicit_wire_reasoning_effort(self):
        from features.auditor.models.wire_protocol import build_request

        providers, models = parse_catalog(PROVIDERS, MODELS)

        def resolve(model_id, effort):
            return resolve_validator(
                providers,
                models,
                validator_id="v",
                model_id=model_id,
                protocol_id=PROTOCOL,
                max_output_tokens=500,
                reasoning_effort=effort,
            )

        for effort in ("low", "medium", "high"):
            validator = resolve("model-a", effort)
            body = json.loads(build_request(validator, "fixture", {}, {}))
            self.assertEqual(body["reasoning_effort"], effort)
        for model, effort in (
            ("model-a", None),
            ("model-a", True),
            ("model-a", []),
            ("model-a", "unknown"),
            ("model-b", "low"),
        ):
            with (
                self.subTest(model=model, effort=effort),
                self.assertRaisesRegex(ValidationError, "config_reasoning_effort"),
            ):
                resolve(model, effort)
        body = json.loads(build_request(resolve("model-b", None), "fixture", {}, {}))
        self.assertNotIn("reasoning_effort", body)

    def test_enforces_academic_routing_privacy(self):
        # A fabricated wire-only provider fixture is not a scientific validator.
        p = provider_wire_fixture(EXPERIMENT.prepare_synthetic("validator-a"))
        r = json.loads(p.body)["provider"]
        self.assertEqual(r["data_collection"], "deny")
        self.assertIs(r["zdr"], True)
        self.assertIs(r["allow_fallbacks"], False)
        self.assertEqual(r["max_price"], {"prompt": 0, "completion": 0, "request": 0})
        self.assertNotEqual(r["data_collection"], "allow")
        self.assertIs(r["require_parameters"], True)
        self.assertEqual(p.identity["request_sha256"], digest(p.body))
        with self.assertRaisesRegex(ValidationError, "unsupported_configuration"):
            EXPERIMENT.prepare_synthetic(p.validator.id)

    def test_wire_contract_is_independent_of_provider_id(self):
        from features.auditor.auditor_utils import encode
        from features.auditor.models.wire_protocol import (
            build_request,
            extract_receipt_usage,
            normalize,
        )
        from features.auditor.tests.fixtures import envelope

        for p in (
            EXPERIMENT.prepare_synthetic("validator-a"),
            provider_wire_fixture(EXPERIMENT.prepare_synthetic("validator-a")),
        ):
            original = json.loads(p.body)
            provider = replace(p.validator.provider, id="independent-provider")
            validator = replace(
                p.validator,
                provider=provider,
                model=replace(p.validator.model, provider_id=provider.id),
            )
            rebuilt = build_request(
                validator,
                original["messages"][0]["content"],
                original["response_format"],
                json.loads(original["messages"][1]["content"]),
                strict_privacy=True,
            )
            self.assertEqual(rebuilt, p.body)
            request = replace(p, validator=validator, body=rebuilt)
            response = envelope(request)
            result = normalize(request, encode(response), validate_decision=lambda _, value: value)
            self.assertEqual(
                extract_receipt_usage(request, result["usage"]),
                {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
            )
            if "cost" in response["usage"]:
                for cost in (None, True, 0.1):
                    response["usage"]["cost"] = cost
                    with self.assertRaisesRegex(ValidationError, "zero_cost_not_confirmed"):
                        normalize(
                            request, encode(response), validate_decision=lambda _, value: value
                        )
            bad = replace(
                validator,
                provider=replace(provider, wire_protocol="unknown"),
                reasoning_effort=None,
            )
            with self.assertRaisesRegex(ValidationError, "request_provider_contract"):
                build_request(bad, "", {}, {})


class TestNormalize(unittest.TestCase):
    def setUp(self):
        self.g, self.q, self.s = [
            EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()
        ]
        self.all = [self.g, self.q, self.s]

    def test_binds_normalized_receipt_provenance(self):
        for p in self.all:
            raw = encode(envelope(p))
            r = EXPERIMENT.normalize(p, raw)
            self.assertEqual(r["identity"], p.identity)
            self.assertEqual(r["response_sha256"], digest(raw))
            self.assertEqual(r["decision"], DECISION)
            self.assertEqual(r["status"], "provisional")
            self.assertNotIn("choices", r)

    def test_rejects_invalid_responses_and_costs(self):
        for p in self.all:
            for change in (
                lambda e: e.update(model="unknown"),
                lambda e: e["choices"][0].update(finish_reason="length"),
                lambda e: e["choices"][0]["message"].update(content="not JSON"),
                lambda e: e["choices"][0]["message"].update(tool_calls=[{}]),
                lambda e: e["usage"].update(total_tokens=31),
            ):
                e = envelope(p)
                change(e)
                with self.assertRaises(ValidationError):
                    EXPERIMENT.normalize(p, encode(e))
        for ids in (["A"], ["A", "B", "C"], ["A", "A", "B"]):
            with self.assertRaisesRegex(ValidationError, "evidence_binding"):
                EXPERIMENT.normalize(
                    self.g, encode(envelope(self.g, dict(DECISION, evidence_ids=ids)))
                )
        for p in (provider_wire_fixture(self.q), provider_wire_fixture(self.s)):
            for cost in (None, 0.01, False):
                e = envelope(p)
                e["usage"]["cost"] = cost
                with self.assertRaisesRegex(ValidationError, "zero_cost"):
                    EXPERIMENT.normalize(p, encode(e))
