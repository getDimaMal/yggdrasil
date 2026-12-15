import pytest

from features.auditor.auditor_utils import ValidationError
from features.auditor.models.catalog_model import parse_catalog, resolve_validator
from features.auditor.tests.fixtures import EXPERIMENT, MODELS, PROTOCOL, PROVIDERS


def test_resolves_models_without_deployment_catalog():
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
    assert validator.model.name == "fixture/added"
    assert validator.provider == providers["provider-a"]
    assert "added" not in models
    assert EXPERIMENT.build_receipt_contexts() == before
    with pytest.raises(TypeError):
        models["added"] = validator.model


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("endpoint", "http://invalid.example"),
        ("endpoint", "https://user@invalid.example"),
        ("credential_ref", "bad name"),
        ("wire_protocol", "unknown"),
    ],
)
def test_rejects_invalid_provider_structure(key, value):
    with pytest.raises(ValidationError, match="config_provider"):
        parse_catalog(
            dict(PROVIDERS, **{"provider-a": dict(PROVIDERS["provider-a"], **{key: value})}),
            MODELS,
        )


@pytest.mark.parametrize(
    "new", [{"provider_id": "unknown", "model_name": "fixture/new"}, MODELS["model-a"]]
)
def test_rejects_invalid_model_contracts(new):
    with pytest.raises(ValidationError):
        parse_catalog(PROVIDERS, dict(MODELS, added=new))


@pytest.mark.parametrize("cap", [0, -1, True, 32769])
def test_rejects_invalid_validator_contracts(cap):
    providers, models = parse_catalog(PROVIDERS, MODELS)
    with pytest.raises(ValidationError):
        resolve_validator(
            providers,
            models,
            validator_id="v",
            model_id="model-a",
            protocol_id=PROTOCOL,
            max_output_tokens=cap,
            reasoning_effort="low",
        )
