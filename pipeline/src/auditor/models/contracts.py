"""Immutable request contracts and existing wire-level statuses."""
from dataclasses import dataclass, field
from typing import TypedDict
import hashlib

class ValidationError(ValueError):
    """Fixed diagnostic, not provider data."""

REASONING_WIRE = "chat-completions-reasoning-v1"
ZERO_COST_WIRE = "chat-completions-zero-cost-v1"
WIRE_PROTOCOLS = frozenset((REASONING_WIRE, ZERO_COST_WIRE))


@dataclass(frozen=True)
class Provider:
    id: str
    endpoint: str
    key_name: str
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
    max_output: int
    reasoning_effort: str | None

    def __post_init__(self):
        if self.provider.wire_protocol == REASONING_WIRE:
            if not isinstance(self.reasoning_effort, str) or self.reasoning_effort not in ("low", "medium", "high"):
                raise ValidationError("config_reasoning_effort")
        elif self.reasoning_effort is not None:
            raise ValidationError("config_reasoning_effort")


class RequestIdentity(TypedDict):
    protocol: str
    baseline_protocol_sha256: str
    scope: str
    task_id: str
    source_sha256: str
    tasks_sha256: str
    payload_sha256: str
    validator_id: str
    provider: str
    model: str
    request_sha256: str

@dataclass(frozen=True)
class PreparedRequest:
    validator: Validator
    task_id: str
    scope: str
    source_sha256: str
    tasks_sha256: str
    protocol_sha256: str
    payload_sha256: str
    primary_ids: tuple
    evidence_ids: tuple
    body: bytes = field(repr=False)
    @property
    def identity(self) -> RequestIdentity:
        return {"protocol": self.validator.protocol_id, "baseline_protocol_sha256": self.protocol_sha256,
                "scope": self.scope, "task_id": self.task_id, "source_sha256": self.source_sha256,
                "tasks_sha256": self.tasks_sha256, "payload_sha256": self.payload_sha256,
                "validator_id": self.validator.id,
                "provider": self.validator.provider.id, "model": self.validator.model.name,
                "request_sha256": hashlib.sha256(self.body).hexdigest()}

FAILURES = frozenset(("http_error", "transport_unknown_outcome", "invalid_response",
                      "unavailable", "not_run", "response_size", "provider_error",
                      "model_identity", "choice_count", "incomplete_response", "unexpected_response",
                      "response_schema", "response_label", "response_rationale",
                      "evidence_binding", "usage_binding", "zero_cost_not_confirmed"))

# Absolute safety ceilings for the bounded auditor; not experiment defaults.
MAX_BATCH_REQUESTS = 12
MIN_REQUEST_SPACING_SECONDS = 61
REQUEST_LIMIT = 6000
RESPONSE_LIMIT = 1_000_000


@dataclass(frozen=True)
class ReceiptIdentity:
    identity: dict
    validator: Validator
    primary_ids: tuple
    evidence_ids: tuple
