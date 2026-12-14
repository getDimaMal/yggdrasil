"""Pure provider/model catalog and validator resolution contracts."""

import re
from dataclasses import dataclass
from types import MappingProxyType

from auditor.models.integrity import ValidationError
from auditor.models.wire import REASONING_WIRE, WIRE_PROTOCOLS


@dataclass(frozen=True)
class Provider:
    id: str
    endpoint: str
    credential_ref: str
    wire_protocol: str


@dataclass(frozen=True)
class Model:
    id: str
    provider_id: str
    name: str


@dataclass(frozen=True)
class Validator:
    id: str
    model: Model
    provider: Provider
    protocol_id: str
    max_output_tokens: int
    reasoning_effort: str | None

    def __post_init__(self):
        if self.provider.wire_protocol == REASONING_WIRE:
            if not isinstance(self.reasoning_effort, str) or self.reasoning_effort not in (
                "low",
                "medium",
                "high",
            ):
                raise ValidationError("config_reasoning_effort")
        elif self.reasoning_effort is not None:
            raise ValidationError("config_reasoning_effort")


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", value)


def parse_catalog(provider_rows, model_rows, *, provider_check=None):
    """Validate catalog structure; optional active policy is supplied by the caller."""
    if not isinstance(provider_rows, dict) or not isinstance(model_rows, dict):
        raise ValidationError("config_schema")
    providers = {}
    for ident, row in provider_rows.items():
        if (
            not _identifier(ident)
            or not isinstance(row, dict)
            or set(row) != {"endpoint", "credential_ref", "wire_protocol"}
            or not isinstance(row["wire_protocol"], str)
            or row["wire_protocol"] not in WIRE_PROTOCOLS
            or not isinstance(row["endpoint"], str)
            or not re.fullmatch(r"https://[^\s/?#@]+(?:/[^\s?#]*)?", row["endpoint"])
            or not isinstance(row["credential_ref"], str)
            or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", row["credential_ref"])
        ):
            raise ValidationError("config_provider")
        provider = Provider(ident, row["endpoint"], row["credential_ref"], row["wire_protocol"])
        if provider_check is not None:
            provider_check(provider)
        providers[ident] = provider
    models = {}
    seen = set()
    for ident, row in model_rows.items():
        if (
            not _identifier(ident)
            or not isinstance(row, dict)
            or set(row) != {"provider_id", "model_name"}
            or not isinstance(row["provider_id"], str)
            or row["provider_id"] not in providers
            or not isinstance(row["model_name"], str)
            or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,200}", row["model_name"])
        ):
            raise ValidationError("config_model")
        key = (row["provider_id"], row["model_name"])
        if key in seen:
            raise ValidationError("config_duplicate_model")
        seen.add(key)
        models[ident] = Model(ident, *key)
    return MappingProxyType(providers), MappingProxyType(models)


def resolve_validator(
    providers, models, *, validator_id, model_id, protocol_id, max_output_tokens, reasoning_effort
):
    """Resolve a reviewed specification; this is not execution authority."""
    if (
        not _identifier(validator_id)
        or not _identifier(model_id)
        or model_id not in models
        or not _identifier(protocol_id)
        or type(max_output_tokens) is not int
        or not 0 < max_output_tokens <= 32768
    ):
        raise ValidationError("config_validator")
    model = models[model_id]
    return Validator(
        validator_id,
        model,
        providers[model.provider_id],
        protocol_id,
        max_output_tokens,
        reasoning_effort,
    )
