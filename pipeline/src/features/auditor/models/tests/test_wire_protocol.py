import json
from dataclasses import replace

import pytest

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


@pytest.fixture
def resolve():
    providers, models = parse_catalog(PROVIDERS, MODELS)

    def resolve_model(model_id, effort):
        return resolve_validator(
            providers,
            models,
            validator_id="v",
            model_id=model_id,
            protocol_id=PROTOCOL,
            max_output_tokens=500,
            reasoning_effort=effort,
        )

    return resolve_model


@pytest.mark.parametrize("effort", ["low", "medium", "high"])
def test_respects_explicit_wire_reasoning_effort(resolve, effort):
    from features.auditor.models.wire_protocol import build_request

    validator = resolve("model-a", effort)
    body = json.loads(build_request(validator, "fixture", {}, {}))
    assert body["reasoning_effort"] == effort


@pytest.mark.parametrize(
    ("model", "effort"),
    [
        ("model-a", None),
        ("model-a", True),
        ("model-a", []),
        ("model-a", "unknown"),
        ("model-b", "low"),
    ],
)
def test_rejects_invalid_reasoning_effort(resolve, model, effort):
    with pytest.raises(ValidationError, match="config_reasoning_effort"):
        resolve(model, effort)


def test_omits_reasoning_effort_when_not_supported(resolve):
    from features.auditor.models.wire_protocol import build_request

    body = json.loads(build_request(resolve("model-b", None), "fixture", {}, {}))
    assert "reasoning_effort" not in body


def test_enforces_academic_routing_privacy():
    # A fabricated wire-only provider fixture is not a scientific validator.
    p = provider_wire_fixture(EXPERIMENT.prepare_synthetic("validator-a"))
    r = json.loads(p.body)["provider"]
    assert r["data_collection"] == "deny"
    assert r["zdr"] is True
    assert r["allow_fallbacks"] is False
    assert r["max_price"] == {"prompt": 0, "completion": 0, "request": 0}
    assert r["data_collection"] != "allow"
    assert r["require_parameters"] is True
    assert p.identity["request_sha256"] == digest(p.body)
    with pytest.raises(ValidationError, match="unsupported_configuration"):
        EXPERIMENT.prepare_synthetic(p.validator.id)


@pytest.mark.parametrize("wire_fixture", [False, True])
def test_wire_contract_is_independent_of_provider_id(wire_fixture, subtests):
    from features.auditor.models.wire_protocol import (
        build_request,
        extract_receipt_usage,
        normalize,
    )

    p = EXPERIMENT.prepare_synthetic("validator-a")
    if wire_fixture:
        p = provider_wire_fixture(p)
    original = json.loads(p.body)
    provider = replace(p.validator.provider, id="independent-provider")
    validator = replace(
        p.validator, provider=provider, model=replace(p.validator.model, provider_id=provider.id)
    )
    rebuilt = build_request(
        validator,
        original["messages"][0]["content"],
        original["response_format"],
        json.loads(original["messages"][1]["content"]),
        strict_privacy=True,
    )
    assert rebuilt == p.body
    request = replace(p, validator=validator, body=rebuilt)
    response = envelope(request)
    result = normalize(request, encode(response), validate_decision=lambda _, value: value)
    assert extract_receipt_usage(request, result["usage"]) == {
        "prompt_tokens": 10,
        "completion_tokens": 20,
        "total_tokens": 30,
    }
    if "cost" in response["usage"]:
        for cost in (None, True, 0.1):
            with subtests.test(cost=cost):
                response["usage"]["cost"] = cost
                with pytest.raises(ValidationError, match="zero_cost_not_confirmed"):
                    normalize(request, encode(response), validate_decision=lambda _, value: value)
    bad = replace(
        validator, provider=replace(provider, wire_protocol="unknown"), reasoning_effort=None
    )
    with pytest.raises(ValidationError, match="request_provider_contract"):
        build_request(bad, "", {}, {})


@pytest.fixture(params=list(EXPERIMENT.get_validators()))
def prepared(request):
    return EXPERIMENT.prepare_synthetic(request.param)


def test_binds_normalized_receipt_provenance(prepared):
    raw = encode(envelope(prepared))
    r = EXPERIMENT.normalize(prepared, raw)
    assert r["identity"] == prepared.identity
    assert r["response_sha256"] == digest(raw)
    assert r["decision"] == DECISION
    assert r["status"] == "provisional"
    assert "choices" not in r


@pytest.mark.parametrize(
    "change",
    [
        lambda e: e.update(model="unknown"),
        lambda e: e["choices"][0].update(finish_reason="length"),
        lambda e: e["choices"][0]["message"].update(content="not JSON"),
        lambda e: e["choices"][0]["message"].update(tool_calls=[{}]),
        lambda e: e["usage"].update(total_tokens=31),
    ],
    ids=["model", "finish-reason", "content", "tool-calls", "total-tokens"],
)
def test_rejects_invalid_responses(prepared, change):
    e = envelope(prepared)
    change(e)
    with pytest.raises(ValidationError):
        EXPERIMENT.normalize(prepared, encode(e))


@pytest.mark.parametrize("ids", [["A"], ["A", "B", "C"], ["A", "A", "B"]])
def test_rejects_invalid_evidence_binding(ids):
    g = EXPERIMENT.prepare_synthetic(next(iter(EXPERIMENT.get_validators())))
    with pytest.raises(ValidationError, match="evidence_binding"):
        EXPERIMENT.normalize(g, encode(envelope(g, dict(DECISION, evidence_ids=ids))))


@pytest.mark.parametrize("validator_id", list(EXPERIMENT.get_validators())[1:])
@pytest.mark.parametrize("cost", [None, 0.01, False])
def test_rejects_invalid_costs(validator_id, cost):
    p = provider_wire_fixture(EXPERIMENT.prepare_synthetic(validator_id))
    e = envelope(p)
    e["usage"]["cost"] = cost
    with pytest.raises(ValidationError, match="zero_cost"):
        EXPERIMENT.normalize(p, encode(e))
