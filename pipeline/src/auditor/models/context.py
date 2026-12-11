"""Immutable storage identity, workflow identity and trusted execution context."""
from dataclasses import dataclass
import re
from auditor.models.integrity import HEX, require
from pathlib import Path

@dataclass(frozen=True)
class StoreConfiguration:
    remote: str | Path
    ref: str
    genesis: str
    read_only: bool = False
    historical_journal: bool = False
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
        require(type(self.read_only) is bool, "store_read_only")
        require(type(self.historical_journal) is bool
                and (not self.historical_journal or self.read_only), "historical_journal_read_only")
        require(self.profile_blob is None or (not self.historical_journal
                and isinstance(self.profile_blob, str) and HEX.fullmatch(self.profile_blob)),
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
    storage_path: Path
    storage_sha256: str
    profile_blob: str
    credential_ref: str

    def __post_init__(self):
        require(isinstance(self.storage_path, Path) and self.storage_path.is_absolute()
                and all(isinstance(v, str) and HEX.fullmatch(v) for v in
                        (self.storage_sha256, self.profile_blob))
                and isinstance(self.credential_ref, str)
                and re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", self.credential_ref),
                "deployment_trust")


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

    def __post_init__(self):
        require(type(self.identity) is WorkflowIdentity
                and type(self.storage) is StoreConfiguration
                and type(self.deployment) is DeploymentTrust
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


@dataclass(frozen=True)
class HistoricalEvidence:
    """Original, immutable research records decoded only for historical verification."""
    preparation_schema: str
    preparation_blob: str
    preparation_bytes: bytes
    history_blob: str
    comparison_blob: str
    assessment_blob: str
    history_path: str
    comparison_path: str
    assessment_path: str
    history_bytes: bytes
    comparison_bytes: bytes
    assessment_bytes: bytes
    baseline_validator: str
    new_validators: tuple
    identity: WorkflowIdentity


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
    historical: HistoricalEvidence | None = None


OWNER_APPROVAL_SCHEMA = "owner-approval"
OWNER_APPROVAL_VERSION = 1
PROFILE_BOUND_APPROVAL_VERSION = 2
OWNER_APPROVAL_FIELDS = {"schema","activation_id","revision","approved_at","expires_at","owner",
        "rights_ref","account_ref","environment_ref","paid_budget","requests",
        "reserved_tokens","minute_tokens","daily_tokens_available",
        "daily_requests_available","exclusive_account_window","public_subset_only","publish_normalized_results"}


def validate_owner_approval_schema(record, *, expected_profile_blob=None):
    """Validate exact approval metadata, not execution authority.

    Version 1 retains the historical plan hashes. New approvals bind the
    independently selected profile as well as the reviewed code revision.
    """
    fields = OWNER_APPROVAL_FIELDS | {"version"}
    version = OWNER_APPROVAL_VERSION
    if expected_profile_blob is not None:
        require(isinstance(expected_profile_blob, str) and HEX.fullmatch(expected_profile_blob),
                "owner_approval_profile")
        fields |= {"profile_blob"}
        version = PROFILE_BOUND_APPROVAL_VERSION
    require(isinstance(record, dict)
            and set(record) == fields
            and record.get("schema") == OWNER_APPROVAL_SCHEMA
            and type(record.get("version")) is int
            and record["version"] == version, "owner_approval")
    if expected_profile_blob is not None:
        require(record["profile_blob"] == expected_profile_blob, "owner_approval_profile")
    return record
