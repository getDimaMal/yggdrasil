"""Immutable experiment profile and reviewed execution limits."""

from dataclasses import dataclass

from auditor.models.integrity import require
from auditor.models.receipts import MAX_RESULT_BYTES
from auditor.models.wire import REQUEST_LIMIT, RESPONSE_LIMIT

# Absolute safety ceilings for the bounded auditor; not experiment defaults.
PROFILE_SCHEMA = "experiment-profile"
PROFILE_VERSION = 3
PREPARATION_SCHEMA = "experiment-preparation"
PREPARATION_VERSION = 2

MAX_BATCH_REQUESTS = 12
MIN_REQUEST_SPACING_SECONDS = 61


@dataclass(frozen=True)
class ExecutionPolicy:
    """Reviewed experiment-specific limits; no universal defaults."""

    provider_id: str
    reserved_tokens: int
    minute_tokens: int
    daily_tokens: int
    spacing_seconds: int
    max_batch_seconds: int
    max_requests: int
    reservation_margin: int
    paid_budget: int
    max_daily_requests: int
    max_approval_seconds: int
    max_request_bytes: int
    max_response_bytes: int
    max_result_bytes: int

    def __post_init__(self):
        require(
            all(
                type(value) is int and 0 < value <= ceiling
                for value, ceiling in (
                    (self.max_request_bytes, REQUEST_LIMIT),
                    (self.max_response_bytes, RESPONSE_LIMIT),
                    (self.max_result_bytes, MAX_RESULT_BYTES),
                )
            ),
            "profile_size_limits",
        )


@dataclass(frozen=True)
class ExperimentProfile:
    """Immutable experiment inputs and prepared plan, independent of results."""

    experiment_id: str
    protocol_id: str
    scope: str
    source_url: str
    source_version: str
    source_sha256: str
    tasks_sha256: str
    protocol_blob: str
    preparation_blob: str
    protocol_bytes: bytes
    tasks_bytes: bytes
    selected_tasks_bytes: bytes
    preparation_bytes: bytes
    validators: tuple
    policy: ExecutionPolicy
    profile_blob: str
    manifest_bytes: bytes
    source_rights_bytes: bytes
