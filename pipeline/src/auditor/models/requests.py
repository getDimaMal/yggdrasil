"""Immutable request identities and prepared request bytes."""

import hashlib
from dataclasses import dataclass, field
from typing import TypedDict

from auditor.models.catalog import Validator


class RequestIdentity(TypedDict):
    protocol_id: str
    protocol_sha256: str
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
        return {
            "protocol_id": self.validator.protocol_id,
            "protocol_sha256": self.protocol_sha256,
            "scope": self.scope,
            "task_id": self.task_id,
            "source_sha256": self.source_sha256,
            "tasks_sha256": self.tasks_sha256,
            "payload_sha256": self.payload_sha256,
            "validator_id": self.validator.id,
            "provider": self.validator.provider.id,
            "model": self.validator.model.name,
            "request_sha256": hashlib.sha256(self.body).hexdigest(),
        }
