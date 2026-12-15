"""Reviewed infrastructure, independent trust anchors and bounded runtime policies."""

import re
from dataclasses import dataclass
from pathlib import Path

from ..auditor_utils import HEX, require

INFRASTRUCTURE_SCHEMA = "experiment-infrastructure"
INFRASTRUCTURE_VERSION = 3

MAX_STORE_GIT_TIMEOUT_SECONDS = 45
MAX_CHECKOUT_GIT_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class JournalConfiguration:
    remote: str | Path
    ref: str
    genesis: str
    git_timeout_seconds: int
    read_only: bool = False
    profile_blob: str | None = None
    experiment_directory: str | None = None
    activation_path: str | None = None
    infrastructure_sha256: str | None = None

    def __post_init__(self):
        require(
            (isinstance(self.remote, Path) and self.remote.is_absolute())
            or (
                isinstance(self.remote, str)
                and re.fullmatch(
                    r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\.git", self.remote
                )
            ),
            "store_remote",
        )
        require(
            isinstance(self.ref, str)
            and re.fullmatch(r"refs/heads/[A-Za-z0-9_/-][A-Za-z0-9_./-]*", self.ref)
            and ".." not in self.ref
            and "//" not in self.ref
            and all(
                not p.startswith(".") and not p.endswith((".lock", "."))
                for p in self.ref.split("/")
            )
            and not self.ref.endswith("/"),
            "store_ref",
        )
        require(isinstance(self.genesis, str) and HEX.fullmatch(self.genesis), "store_genesis")
        require(
            type(self.git_timeout_seconds) is int
            and 0 < self.git_timeout_seconds <= MAX_STORE_GIT_TIMEOUT_SECONDS,
            "store_git_timeout",
        )
        require(type(self.read_only) is bool, "store_read_only")
        require(
            self.profile_blob is None
            or (isinstance(self.profile_blob, str) and HEX.fullmatch(self.profile_blob)),
            "store_profile_binding",
        )
        require(
            isinstance(self.experiment_directory, str)
            and re.fullmatch(
                r"data/studies/[a-z0-9]+(?:-[a-z0-9]+)*/experiments/[a-z0-9]+(?:-[a-z0-9]+)*",
                self.experiment_directory,
            ),
            "store_experiment_directory",
        )
        require(
            self.ref == "refs/heads/experiment/" + self.experiment_directory.rsplit("/", 1)[-1],
            "store_experiment_ref",
        )
        require(self.profile_blob is not None, "store_profile_binding")
        require(
            self.activation_path == "pipeline/.auditor-activation.json"
            and isinstance(self.infrastructure_sha256, str)
            and HEX.fullmatch(self.infrastructure_sha256),
            "store_infrastructure_binding",
        )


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
        require(
            isinstance(self.repository, str)
            and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", self.repository),
            "context_repository",
        )
        require(
            isinstance(self.ref, str)
            and re.fullmatch(r"refs/heads/[A-Za-z0-9_./-]+", self.ref)
            and ".." not in self.ref,
            "context_ref",
        )
        require(
            isinstance(self.actor, str) and re.fullmatch(r"[A-Za-z0-9-]+", self.actor),
            "context_actor",
        )
        require(
            isinstance(self.workflow_path, str)
            and re.fullmatch(r"\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml", self.workflow_path),
            "context_workflow",
        )
        require(type(self.workflow_id) is int and self.workflow_id > 0, "context_workflow")
        require(
            all(
                isinstance(v, str) and 0 < len(v) <= 200 and v.isprintable()
                for v in (self.workflow_name, self.job_key, self.job_name)
            ),
            "context_job",
        )
        require(
            isinstance(self.activation_path, str)
            and re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", self.activation_path)
            and all(p not in (".", "..") for p in self.activation_path.split("/")),
            "context_activation_path",
        )

    @property
    def workflow(self):
        return self.repository + "/" + self.workflow_path + "@" + self.ref


# Absolute safety ceilings; reviewed infrastructure may choose tighter bounds.
MAX_CLAIM_WAIT_SECONDS = 150
MAX_CLAIM_POLL_SECONDS = 30


# Transport safety ceilings, not runtime defaults.
MAX_CONNECT_TIMEOUT_SECONDS = 10
MAX_REQUEST_TIMEOUT_SECONDS = 60
CURL_VERSION_TIMEOUT_SECONDS = 5
PROCESS_EXIT_GRACE_SECONDS = 5
MAX_ATTEMPT_SECONDS = (
    MAX_REQUEST_TIMEOUT_SECONDS + CURL_VERSION_TIMEOUT_SECONDS + PROCESS_EXIT_GRACE_SECONDS
)


@dataclass(frozen=True)
class TransportPolicy:
    connect_timeout_seconds: int
    request_timeout_seconds: int

    def __post_init__(self):
        require(
            type(self.request_timeout_seconds) is int
            and 0 < self.request_timeout_seconds <= MAX_REQUEST_TIMEOUT_SECONDS
            and type(self.connect_timeout_seconds) is int
            and 0
            < self.connect_timeout_seconds
            <= min(self.request_timeout_seconds, MAX_CONNECT_TIMEOUT_SECONDS),
            "runtime_transport_policy",
        )

    @property
    def attempt_seconds(self):
        return (
            self.request_timeout_seconds + CURL_VERSION_TIMEOUT_SECONDS + PROCESS_EXIT_GRACE_SECONDS
        )


@dataclass(frozen=True)
class RuntimePolicy:
    claim_wait_seconds: int
    claim_poll_seconds: int
    transport: TransportPolicy
    checkout_git_timeout_seconds: int

    def __post_init__(self):
        require(
            type(self.claim_wait_seconds) is int
            and 0 < self.claim_wait_seconds <= MAX_CLAIM_WAIT_SECONDS
            and type(self.claim_poll_seconds) is int
            and 0 < self.claim_poll_seconds <= min(self.claim_wait_seconds, MAX_CLAIM_POLL_SECONDS),
            "runtime_claim_policy",
        )
        require(type(self.transport) is TransportPolicy, "runtime_transport_policy")
        require(
            type(self.checkout_git_timeout_seconds) is int
            and 0 < self.checkout_git_timeout_seconds <= MAX_CHECKOUT_GIT_TIMEOUT_SECONDS,
            "runtime_git_timeout",
        )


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
