"""Immutable storage identity, workflow identity and trusted execution context."""
from dataclasses import dataclass
import re
from auditor.models.integrity import HEX, require
from auditor.models.contracts import REQUEST_LIMIT, RESPONSE_LIMIT
from auditor.models.receipts import MAX_RESULT_BYTES
from pathlib import Path

MAX_STORE_GIT_TIMEOUT_SECONDS = 45
MAX_CHECKOUT_GIT_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class StoreConfiguration:
    remote: str | Path
    ref: str
    genesis: str
    git_timeout_seconds: int
    read_only: bool = False
    profile_blob: str | None = None

    def __post_init__(self):
        require((isinstance(self.remote, Path) and self.remote.is_absolute())
                or (isinstance(self.remote, str) and re.fullmatch(
                    r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\.git", self.remote)),
                "store_remote")
        require(isinstance(self.ref, str) and re.fullmatch(
                    r"refs/heads/[A-Za-z0-9_/-][A-Za-z0-9_./-]*", self.ref)
                and ".." not in self.ref and "//" not in self.ref
                and all(not p.startswith(".") and not p.endswith((".lock", "."))
                        for p in self.ref.split("/"))
                and not self.ref.endswith("/"), "store_ref")
        require(isinstance(self.genesis, str) and HEX.fullmatch(self.genesis), "store_genesis")
        require(type(self.git_timeout_seconds) is int
                and 0 < self.git_timeout_seconds <= MAX_STORE_GIT_TIMEOUT_SECONDS,
                "store_git_timeout")
        require(type(self.read_only) is bool, "store_read_only")
        require(self.profile_blob is None or (
                isinstance(self.profile_blob, str) and HEX.fullmatch(self.profile_blob)),
                "store_profile_binding")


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
class DeploymentTrust:
    """External trust anchors for one reviewed execution, not a catalog."""
    infrastructure_path: Path
    infrastructure_sha256: str
    profile_blob: str
    credential_ref: str

    def __post_init__(self):
        require(isinstance(self.infrastructure_path, Path) and self.infrastructure_path.is_absolute()
                and all(isinstance(v, str) and HEX.fullmatch(v) for v in
                        (self.infrastructure_sha256, self.profile_blob))
                and isinstance(self.credential_ref, str)
                and re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", self.credential_ref),
                "deployment_trust")


# Absolute safety ceilings; reviewed infrastructure may choose tighter bounds.
MAX_CLAIM_WAIT_SECONDS = 150
MAX_CLAIM_POLL_SECONDS = 30


# Transport safety ceilings, not runtime defaults.
MAX_CONNECT_TIMEOUT_SECONDS = 10
MAX_REQUEST_TIMEOUT_SECONDS = 60
CURL_VERSION_TIMEOUT_SECONDS = 5
PROCESS_EXIT_GRACE_SECONDS = 5
MAX_ATTEMPT_SECONDS = MAX_REQUEST_TIMEOUT_SECONDS + CURL_VERSION_TIMEOUT_SECONDS + PROCESS_EXIT_GRACE_SECONDS


@dataclass(frozen=True)
class TransportPolicy:
    connect_timeout_seconds: int
    request_timeout_seconds: int

    def __post_init__(self):
        require(type(self.request_timeout_seconds) is int
                and 0 < self.request_timeout_seconds <= MAX_REQUEST_TIMEOUT_SECONDS
                and type(self.connect_timeout_seconds) is int
                and 0 < self.connect_timeout_seconds <= min(
                    self.request_timeout_seconds, MAX_CONNECT_TIMEOUT_SECONDS),
                "runtime_transport_policy")

    @property
    def attempt_seconds(self):
        return self.request_timeout_seconds + CURL_VERSION_TIMEOUT_SECONDS + PROCESS_EXIT_GRACE_SECONDS


@dataclass(frozen=True)
class RuntimePolicy:
    claim_wait_seconds: int
    claim_poll_seconds: int
    transport: TransportPolicy
    checkout_git_timeout_seconds: int

    def __post_init__(self):
        require(type(self.claim_wait_seconds) is int
                and 0 < self.claim_wait_seconds <= MAX_CLAIM_WAIT_SECONDS
                and type(self.claim_poll_seconds) is int
                and 0 < self.claim_poll_seconds <= min(
                    self.claim_wait_seconds, MAX_CLAIM_POLL_SECONDS),
                "runtime_claim_policy")
        require(type(self.transport) is TransportPolicy, "runtime_transport_policy")
        require(type(self.checkout_git_timeout_seconds) is int
                and 0 < self.checkout_git_timeout_seconds <= MAX_CHECKOUT_GIT_TIMEOUT_SECONDS,
                "runtime_git_timeout")


@dataclass(frozen=True)
class ExecutionContext:
    """Trusted external composition; not constructible from an activation file.

    The caller must independently approve this exact revision, identity and
    storage configuration. Metadata alone is not execution authority.
    """
    identity: WorkflowIdentity
    storage: StoreConfiguration
    reviewed_revision: str
    deployment: DeploymentTrust
    runtime: RuntimePolicy

    def __post_init__(self):
        require(type(self.identity) is WorkflowIdentity
                and type(self.storage) is StoreConfiguration
                and type(self.deployment) is DeploymentTrust
                and type(self.runtime) is RuntimePolicy
                and not self.storage.read_only
                and isinstance(self.reviewed_revision, str)
                and HEX.fullmatch(self.reviewed_revision), "execution_context")
        require(self.storage.remote == "https://github.com/" + self.identity.repository + ".git",
                "execution_storage_repository")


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
        require(all(type(value) is int and 0 < value <= ceiling for value, ceiling in (
            (self.max_request_bytes, REQUEST_LIMIT),
            (self.max_response_bytes, RESPONSE_LIMIT),
            (self.max_result_bytes, MAX_RESULT_BYTES))), "profile_size_limits")


@dataclass(frozen=True)
class ExperimentProfile:
    """Immutable experiment inputs and prepared plan, independent of results."""
    experiment_id: str
    protocol_id: str
    scope: str
    preparation_schema: str
    source_url: str
    source_version: str
    source_sha256: str
    task_sha256: str
    protocol_blob: str
    preparation_blob: str
    protocol_bytes: bytes
    primary_bytes: bytes
    selected_tasks_bytes: bytes
    preparation_bytes: bytes
    validators: tuple
    policy: ExecutionPolicy
    profile_blob: str
    manifest_bytes: bytes
    source_rights_bytes: bytes


OWNER_APPROVAL_SCHEMA = "owner-approval"
OWNER_APPROVAL_VERSION = 2
OWNER_APPROVAL_FIELDS = {"schema","version","profile_blob","activation_id","revision","approved_at","expires_at","owner",
        "rights_ref","account_ref","environment_ref","paid_budget","requests",
        "reserved_tokens","minute_tokens","daily_tokens_available",
        "daily_requests_available","exclusive_account_window","public_subset_only","publish_normalized_results"}


def validate_owner_approval_schema(record, *, expected_profile_blob):
    """Validate the single profile-bound metadata contract, not execution authority."""
    require(isinstance(expected_profile_blob, str) and HEX.fullmatch(expected_profile_blob),
            "owner_approval_profile")
    require(isinstance(record, dict)
            and set(record) == OWNER_APPROVAL_FIELDS
            and record.get("schema") == OWNER_APPROVAL_SCHEMA
            and type(record.get("version")) is int
            and record["version"] == OWNER_APPROVAL_VERSION, "owner_approval")
    require(record["profile_blob"] == expected_profile_blob, "owner_approval_profile")
    return record
