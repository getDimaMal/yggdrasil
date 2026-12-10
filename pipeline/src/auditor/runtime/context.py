"""Explicit workflow identity and separately approved execution composition.

The historical identity is reconstructed from reviewed pilot records. It is
not a runtime configuration or evidence of a new execution authorization.
"""
from dataclasses import dataclass
import json
import re
from pathlib import Path
from auditor.contracts import ValidationError
from auditor.integrity import HEX, digest, require
from auditor.storage.configuration import StoreConfiguration

HISTORICAL_CONFIG = Path(__file__).parents[1] / "config" / "historical_wa_va_v1.json"
HISTORICAL_SHA256 = "bf180d2d6dc60dcefd3bb4838f2282a7e44149908d8728815c60319e690889bc"


@dataclass(frozen=True)
class WorkflowIdentity:
    repository: str
    ref: str
    actor: str
    workflow_path: str
    workflow_id: int
    workflow_name: str
    job_key: str
    job_name: str
    activation_path: str

    def __post_init__(self):
        require(isinstance(self.repository, str) and re.fullmatch(
            r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", self.repository), "context_repository")
        require(isinstance(self.ref, str) and re.fullmatch(
            r"refs/heads/[A-Za-z0-9_./-]+", self.ref) and ".." not in self.ref,
            "context_ref")
        require(isinstance(self.actor, str) and re.fullmatch(r"[A-Za-z0-9-]+", self.actor),
            "context_actor")
        require(isinstance(self.workflow_path, str) and re.fullmatch(
            r"\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml", self.workflow_path),
            "context_workflow")
        require(type(self.workflow_id) is int and self.workflow_id > 0, "context_workflow")
        require(all(isinstance(v, str) and 0 < len(v) <= 200 and v.isprintable()
                    for v in (self.workflow_name, self.job_key, self.job_name)), "context_job")
        require(isinstance(self.activation_path, str) and re.fullmatch(
            r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", self.activation_path)
            and all(p not in (".", "..") for p in self.activation_path.split("/")),
            "context_activation_path")

    @property
    def workflow(self):
        return self.repository + "/" + self.workflow_path + "@" + self.ref


@dataclass(frozen=True)
class ExecutionContext:
    """Trusted external composition; not constructible from an activation file.

    The caller must independently approve this exact revision, identity and
    storage configuration. Metadata alone is not execution authority.
    """
    identity: WorkflowIdentity
    storage: StoreConfiguration
    reviewed_revision: str

    def __post_init__(self):
        require(type(self.identity) is WorkflowIdentity
                and type(self.storage) is StoreConfiguration
                and not self.storage.read_only
                and isinstance(self.reviewed_revision, str)
                and HEX.fullmatch(self.reviewed_revision), "execution_context")
        require(self.storage.remote == "https://github.com/" + self.identity.repository + ".git",
                "execution_storage_repository")


def require_execution_context(context, store):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require(store.configuration == context.storage, "execution_storage_binding")
    return context


def load_historical_identity():
    """Read the pinned reconstructed provenance independently of active settings."""
    try:
        raw = HISTORICAL_CONFIG.read_bytes()
        require(digest(raw) == HISTORICAL_SHA256, "historical_infrastructure_digest")
        return WorkflowIdentity(**json.loads(raw))
    except (OSError, ValueError, TypeError):
        raise ValidationError("historical_infrastructure_read") from None
