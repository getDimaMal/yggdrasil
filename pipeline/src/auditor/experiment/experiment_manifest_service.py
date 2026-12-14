"""Explicit bounded configuration readers and independent reviewed pins."""

import json
import re
from pathlib import PurePosixPath

from auditor.auditor_utils import HEX, ID, ValidationError, digest, encode, git_blob_digest, require
from auditor.models.catalog import parse_catalog, resolve_validator
from auditor.models.context import ExecutionTrust
from auditor.models.experiment import (
    PREPARATION_SCHEMA,
    PREPARATION_VERSION,
    PROFILE_SCHEMA,
    PROFILE_VERSION,
    ExecutionPolicy,
    ExperimentProfile,
)
from auditor.models.infrastructure import (
    INFRASTRUCTURE_SCHEMA,
    INFRASTRUCTURE_VERSION,
    JournalConfiguration,
    RuntimePolicy,
    TransportPolicy,
    WorkflowIdentity,
)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError("config_duplicate_key")
        result[key] = value
    return result


def _read_pinned_bytes(path, expected, code, *, blob=True, maximum=2_000_000):
    try:
        with path.open("rb") as stream:
            raw = stream.read(maximum + 1)
        require(0 < len(raw) <= maximum, code)
        actual = git_blob_digest(raw) if blob else digest(raw)
        require(actual == expected, code)
        json.loads(raw, object_pairs_hook=_unique_object)
        return raw
    except ValidationError:
        raise
    except (OSError, ValueError, TypeError):
        raise ValidationError(code) from None


def _resolve_data_path(inventory, value, *, active_directory=None, index=None):
    """Resolve a canonical repository-relative data path, without escaping data/."""
    require(isinstance(value, str) and "\\" not in value, "profile_path")
    path = PurePosixPath(value)
    require(
        not path.is_absolute()
        and ".." not in path.parts
        and str(path) == value
        and len(path.parts) > 1
        and path.parts[0] == "data",
        "profile_path",
    )
    try:
        if active_directory is not None and value.startswith(active_directory + "/"):
            require(value not in index, "profile_active_path_conflict")
            return inventory.resolve_path(value, index={value: value})
        return inventory.resolve_path(value, index=index)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ValidationError("profile_path") from exc


def _require_fields(value, names, code):
    require(isinstance(value, dict) and set(value) == set(names.split()), code)
    return value


def _read_reference(resolve, ref, code, *, blob=True):
    key = "git_blob_sha256" if blob else "sha256"
    _require_fields(ref, "path " + key, "profile_reference")
    require(isinstance(ref[key], str) and HEX.fullmatch(ref[key]), "profile_reference")
    return _read_pinned_bytes(resolve(ref["path"]), ref[key], code, blob=blob)


def _resolve_validators(doc, protocol_id, provider_id):
    """Resolve the ordered validator set directly from a pinned experiment profile."""
    providers, models = parse_catalog(doc["providers"], doc["models"])
    rows = doc["validators"]
    require(isinstance(rows, list) and bool(rows), "profile_validator_binding")
    validators = []
    for row in rows:
        _require_fields(
            row, "id model_id max_output_tokens reasoning_effort", "profile_validator_binding"
        )
        validators.append(
            resolve_validator(
                providers,
                models,
                validator_id=row["id"],
                model_id=row["model_id"],
                protocol_id=protocol_id,
                max_output_tokens=row["max_output_tokens"],
                reasoning_effort=row["reasoning_effort"],
            )
        )
    require(
        len({v.id for v in validators}) == len(validators)
        and len({v.model.id for v in validators}) == len(validators)
        and set(providers) == {provider_id}
        and {v.model.id for v in validators} == set(models),
        "profile_validator_binding",
    )
    return tuple(validators)


def _parse_profile(manifest_bytes, profile_blob, *, read):
    doc = json.loads(manifest_bytes, object_pairs_hook=_unique_object)
    _require_fields(
        doc,
        "schema version experiment_id protocol_id scope inputs "
        "providers models validators execution_policy preparation",
        "profile_schema",
    )
    require(
        doc["schema"] == PROFILE_SCHEMA
        and type(doc["version"]) is int
        and doc["version"] == PROFILE_VERSION
        and all(
            isinstance(doc[k], str) and ID.fullmatch(doc[k])
            for k in ("experiment_id", "protocol_id", "scope")
        ),
        "profile_schema",
    )
    inputs = _require_fields(doc["inputs"], "protocol tasks source_rights", "profile_schema")
    limits = _require_fields(
        doc["execution_policy"],
        "provider_id reserved_tokens minute_tokens daily_tokens "
        "spacing_seconds max_batch_seconds max_requests reservation_margin paid_budget "
        "max_daily_requests max_approval_seconds max_request_bytes max_response_bytes max_result_bytes",
        "profile_schema",
    )
    require(
        isinstance(limits["provider_id"], str)
        and ID.fullmatch(limits["provider_id"])
        and type(limits["paid_budget"]) is int
        and limits["paid_budget"] == 0
        and all(
            type(v) is int and v > 0
            for k, v in limits.items()
            if k not in ("provider_id", "paid_budget")
        ),
        "profile_resource_policy",
    )
    policy = ExecutionPolicy(**limits)
    baseline = read(inputs["protocol"], "baseline_protocol_digest")
    method = _require_fields(
        json.loads(baseline),
        "schema version protocol_id system_instructions response_format payload",
        "scientific_protocol_schema",
    )
    require(
        method["schema"] == "scientific-protocol"
        and type(method["version"]) is int
        and method["version"] == 2
        and method["protocol_id"] == doc["protocol_id"]
        and isinstance(method["system_instructions"], str)
        and bool(method["system_instructions"].strip())
        and isinstance(method["response_format"], dict)
        and isinstance(method["payload"], dict),
        "scientific_protocol_schema",
    )
    primary = read(inputs["tasks"], "task_snapshot_digest", blob=False)
    rights_raw = read(inputs["source_rights"], "profile_rights_digest")
    rights = json.loads(rights_raw, object_pairs_hook=_unique_object)
    _require_fields(
        rights,
        "schema reviewed_at dataset release source_url nodes_sha256 primary_tasks_sha256 "
        "evidence dataset_catalog permissions decision note execution_authorized",
        "source_rights_schema",
    )
    require(
        rights["schema"] == "source-rights-v1"
        and rights["execution_authorized"] is False
        and rights["decision"] == "source_rights_evidence_only",
        "source_rights_schema",
    )
    report = _require_fields(
        doc["preparation"],
        "schema version mode experiment_id source_sha256 task_ids "
        "descriptor_count requests provider_calls canonical_changes execution_authorized",
        "experiment_preparation",
    )
    require(
        report["schema"] == PREPARATION_SCHEMA
        and type(report["version"]) is int
        and report["version"] == PREPARATION_VERSION,
        "experiment_preparation",
    )
    task_sha = inputs["tasks"]["sha256"]
    source_sha = rights["nodes_sha256"]
    require(
        isinstance(source_sha, str)
        and HEX.fullmatch(source_sha)
        and rights["primary_tasks_sha256"] == task_sha
        and report["source_sha256"] == source_sha,
        "profile_source_binding",
    )
    tasks = json.loads(primary)
    by_id = {t["task_id"]: t for t in tasks}
    selected = report["task_ids"]
    require(
        isinstance(selected, list)
        and selected
        and all(isinstance(t, str) for t in selected)
        and len(by_id) == len(tasks)
        and len(selected) == len(set(selected))
        and set(selected) <= set(by_id),
        "profile_task_selection",
    )
    validators = _resolve_validators(doc, doc["protocol_id"], policy.provider_id)
    preparation = encode(report)
    return ExperimentProfile(
        experiment_id=doc["experiment_id"],
        protocol_id=doc["protocol_id"],
        scope=doc["scope"],
        source_url=rights["source_url"],
        source_version=rights["release"],
        source_sha256=source_sha,
        tasks_sha256=task_sha,
        protocol_blob=inputs["protocol"]["git_blob_sha256"],
        preparation_blob=git_blob_digest(preparation),
        protocol_bytes=baseline,
        tasks_bytes=primary,
        selected_tasks_bytes=encode([by_id[tid] for tid in selected]),
        preparation_bytes=preparation,
        validators=validators,
        policy=policy,
        profile_blob=profile_blob,
        manifest_bytes=manifest_bytes,
        source_rights_bytes=rights_raw,
    )


class ExperimentManifestService:
    def __init__(self, inventory):
        self._inventory = inventory

    def load_profile(self, path, *, expected_blob, active_directory=None):
        """Read independently pinned inputs; a profile never grants execution authority."""
        try:
            require(
                isinstance(expected_blob, str) and HEX.fullmatch(expected_blob), "profile_digest"
            )
            inventory = self._inventory
            index = None
            if active_directory is not None:
                require(
                    isinstance(active_directory, str)
                    and re.fullmatch(
                        r"data/studies/[a-z0-9]+(?:-[a-z0-9]+)*/"
                        r"experiments/[a-z0-9]+(?:-[a-z0-9]+)*",
                        active_directory,
                    )
                    and path == active_directory + "/profile.json",
                    "profile_active_directory",
                )
                manifest = active_directory + "/manifest.json"
                require(
                    not inventory.resolve_path(manifest, index={manifest: manifest}).exists(),
                    "profile_active_finalized",
                )
                release, local = inventory.load_inventory()
                index = inventory.build_path_index(
                    release or {"generated": [], "evidence_objects": []},
                    [row for doc in local.values() for row in doc["artifacts"]],
                )

            def resolve(value):
                return _resolve_data_path(
                    inventory, value, active_directory=active_directory, index=index
                )

            raw = _read_pinned_bytes(resolve(path), expected_blob, "profile_digest")

            def read(ref, code, *, blob=True):
                return _read_reference(resolve, ref, code, blob=blob)

            profile = _parse_profile(raw, expected_blob, read=read)
            if active_directory is not None:
                require(
                    profile.experiment_id == active_directory.rsplit("/", 1)[-1],
                    "profile_active_directory",
                )
            return profile
        except ValidationError:
            raise
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
            raise ValidationError("profile_schema") from None

    @staticmethod
    def load_infrastructure(deployment, *, reviewed_revision=None):
        """
        Read one independently pinned execution companion; never authorize a run.

        Derive journal coordinates from the workflow and independently reviewed revision.
        """
        require(type(deployment) is ExecutionTrust, "deployment_trust")
        raw = _read_pinned_bytes(
            deployment.infrastructure_path,
            deployment.infrastructure_sha256,
            "infrastructure_digest",
            blob=False,
            maximum=100_000,
        )
        try:
            doc = _require_fields(
                json.loads(raw),
                "schema version profile_blob workflow journal runtime",
                "infrastructure_schema",
            )
            require(
                doc["schema"] == INFRASTRUCTURE_SCHEMA
                and type(doc["version"]) is int
                and doc["version"] == INFRASTRUCTURE_VERSION,
                "infrastructure_schema",
            )
            require(doc["profile_blob"] == deployment.profile_blob, "infrastructure_profile")
            workflow = _require_fields(
                doc["workflow"],
                "repository ref actor workflow_path workflow_id "
                "workflow_name job_key job_name activation_path",
                "infrastructure_schema",
            )
            identity = WorkflowIdentity(**workflow)
            journal = _require_fields(
                doc["journal"], "experiment_directory git_timeout_seconds", "infrastructure_schema"
            )
            require(
                isinstance(reviewed_revision, str) and HEX.fullmatch(reviewed_revision),
                "execution_revision",
            )
            configuration = JournalConfiguration(
                remote="https://github.com/" + identity.repository + ".git",
                ref=identity.ref,
                genesis=reviewed_revision,
                git_timeout_seconds=journal["git_timeout_seconds"],
                profile_blob=doc["profile_blob"],
                experiment_directory=journal["experiment_directory"],
                activation_path=identity.activation_path,
                infrastructure_sha256=deployment.infrastructure_sha256,
            )
            runtime_fields = _require_fields(
                doc["runtime"],
                "claim_wait_seconds claim_poll_seconds transport checkout_git_timeout_seconds",
                "infrastructure_schema",
            )
            transport = TransportPolicy(
                **_require_fields(
                    runtime_fields["transport"],
                    "connect_timeout_seconds request_timeout_seconds",
                    "infrastructure_schema",
                )
            )
            runtime = RuntimePolicy(
                runtime_fields["claim_wait_seconds"],
                runtime_fields["claim_poll_seconds"],
                transport,
                runtime_fields["checkout_git_timeout_seconds"],
            )
            return identity, configuration, runtime
        except ValidationError:
            raise
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ValidationError("infrastructure_schema") from None

    @staticmethod
    def verify_profile(profile, expected_blob):
        """
        Re-resolve the exact pinned bytes at the execution trust boundary.

        A frozen dataclass prevents accidental mutation, not construction of a
        replacement carrying the old digest. Never trust resolved fields alone.
        No filesystem or network access occurs during this verification.
        """
        require(type(profile) is ExperimentProfile, "execution_profile_binding")

        def checked(raw, expected, code, *, blob=True):
            require(type(raw) is bytes and 0 < len(raw) <= 2_000_000, code)
            actual = git_blob_digest(raw) if blob else digest(raw)
            require(actual == expected, code)
            json.loads(raw, object_pairs_hook=_unique_object)
            return raw

        try:
            raw = checked(profile.manifest_bytes, expected_blob, "execution_profile_pin")
            values = {
                "baseline_protocol_digest": profile.protocol_bytes,
                "task_snapshot_digest": profile.tasks_bytes,
                "profile_rights_digest": profile.source_rights_bytes,
            }

            def read(ref, code, *, blob=True):
                key = "git_blob_sha256" if blob else "sha256"
                _require_fields(ref, "path " + key, "profile_reference")
                return checked(values[code], ref[key], code, blob=blob)

            resolved = _parse_profile(raw, expected_blob, read=read)
            require(resolved == profile, "execution_profile_binding")
        except ValidationError:
            raise
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ValidationError("execution_profile_binding") from None
