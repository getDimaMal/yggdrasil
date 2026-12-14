"""Independent trust anchors and trusted execution context."""

import re
from dataclasses import dataclass
from pathlib import Path

from auditor.models.infrastructure import JournalConfiguration, RuntimePolicy, WorkflowIdentity
from auditor.models.integrity import HEX, require


@dataclass(frozen=True)
class ExecutionTrust:
    """External trust anchors for one reviewed execution, not a catalog."""

    infrastructure_path: Path
    infrastructure_sha256: str
    profile_blob: str
    credential_ref: str

    def __post_init__(self):
        require(
            isinstance(self.infrastructure_path, Path)
            and self.infrastructure_path.is_absolute()
            and all(
                isinstance(v, str) and HEX.fullmatch(v)
                for v in (self.infrastructure_sha256, self.profile_blob)
            )
            and isinstance(self.credential_ref, str)
            and re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", self.credential_ref),
            "deployment_trust",
        )


@dataclass(frozen=True)
class ExecutionContext:
    """
    Trusted external composition; not constructible from an activation file.

    The caller must independently approve this exact revision, identity and
    storage configuration. Metadata alone is not execution authority.
    """

    identity: WorkflowIdentity
    journal: JournalConfiguration
    reviewed_revision: str
    deployment: ExecutionTrust
    runtime: RuntimePolicy

    def __post_init__(self):
        require(
            type(self.identity) is WorkflowIdentity
            and type(self.journal) is JournalConfiguration
            and type(self.deployment) is ExecutionTrust
            and type(self.runtime) is RuntimePolicy
            and not self.journal.read_only
            and isinstance(self.reviewed_revision, str)
            and HEX.fullmatch(self.reviewed_revision),
            "execution_context",
        )
        require(
            self.journal.remote == "https://github.com/" + self.identity.repository + ".git",
            "execution_storage_repository",
        )
        require(
            self.journal.experiment_directory is not None
            and self.journal.activation_path is not None,
            "execution_storage_contract",
        )
        require(
            self.journal.ref == self.identity.ref
            and self.journal.genesis == self.reviewed_revision,
            "execution_storage_revision",
        )
        require(
            self.journal.profile_blob == self.deployment.profile_blob
            and self.journal.infrastructure_sha256 == self.deployment.infrastructure_sha256
            and self.journal.activation_path == self.identity.activation_path,
            "execution_storage_binding",
        )
