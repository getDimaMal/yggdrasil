"""Explicit bounded configuration readers and independent reviewed pins."""
import hashlib
import json
from pathlib import Path, PurePosixPath

from auditor.models.contracts import ValidationError
from auditor.models.integrity import digest, require, encode, HEX, ID
from auditor.models.context import (StoreConfiguration, WorkflowIdentity, ExperimentProfile, ProspectiveProfile, ExecutionPolicy,
    OWNER_APPROVAL_FIELDS, OWNER_APPROVAL_SCHEMA, OWNER_APPROVAL_VERSION, validate_owner_approval_schema)
from auditor.models.catalog import parse_catalog, resolve_validator
from auditor.models.receipts import RESULT_FIELDS, result_envelope


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError("config_duplicate_key")
        result[key] = value
    return result


def _read_config(path, *, expected_blob=None, digest_error="historical_config_digest"):
    try:
        raw = path.read_bytes()
        if not 0 < len(raw) <= 100_000:
            raise ValidationError("config_size")
        if expected_blob is not None:
            actual = hashlib.sha256(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
            if actual != expected_blob:
                raise ValidationError(digest_error)
        return json.loads(raw, object_pairs_hook=_unique_object)
    except ValidationError:
        raise
    except (OSError, ValueError, TypeError):
        raise ValidationError("config_read") from None


# The provider file is the sole source of reviewed credential destinations.
# Changing its bytes requires reviewing the new provider configuration and pin.
PROVIDERS_CONFIG = Path(__file__).parent / "providers.json"
PROVIDERS_BLOB = "139c472f089f4f9ae58dc483a2fee502409af1be14d39f839efefe6d5fd6d87c"


def load_reviewed_providers():
    """Read the exact reviewed provider catalog; never trust a caller's path."""
    return _read_config(PROVIDERS_CONFIG, expected_blob=PROVIDERS_BLOB,
                        digest_error="provider_config_digest")


# Review pin for the current deployment; changing the target requires review,
# not merely editing a manifest or passing a different remote to a runner.
CONFIG = Path(__file__).parents[1] / "config" / "storage.json"
CONFIG_SHA256 = "4b1c0b25c5fe96b1d8b241ca963b855477e52fcf38d28044218378a6101535d5"

def load_storage_configuration():
    """Explicitly read the reviewed target; no arbitrary path or remote override."""
    try:
        raw = CONFIG.read_bytes()
        require(digest(raw) == CONFIG_SHA256, "storage_config_digest")
        return StoreConfiguration(**json.loads(raw))
    except (OSError, ValueError, TypeError):
        raise ValidationError("storage_config_read") from None


def _pinned_bytes(path, expected, code, *, blob=True, maximum=2_000_000):
    try:
        with path.open("rb") as stream:
            raw = stream.read(maximum + 1)
        require(0 < len(raw) <= maximum, code)
        actual = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw) if blob else digest(raw)
        require(actual == expected, code)
        json.loads(raw, object_pairs_hook=_unique_object)
        return raw
    except ValidationError:
        raise
    except (OSError, ValueError, TypeError):
        raise ValidationError(code) from None


def _profile_file(root, value):
    """Resolve a canonical repository-relative data path, without escaping data/."""
    require(isinstance(value, str) and "\\" not in value, "profile_path")
    path = PurePosixPath(value)
    require(not path.is_absolute() and ".." not in path.parts
            and str(path) == value and len(path.parts) > 1
            and path.parts[0] == "data", "profile_path")
    resolved = (root / value).resolve()
    require(resolved.is_relative_to(root / "data"), "profile_path")
    return resolved


def _fields(value, names, code):
    require(isinstance(value, dict) and set(value) == set(names.split()), code)
    return value


def _reference(root, ref, code, *, blob=True):
    key = "git_blob_sha256" if blob else "sha256"
    _fields(ref, "path " + key, "profile_reference")
    require(isinstance(ref[key], str) and HEX.fullmatch(ref[key]), "profile_reference")
    return _pinned_bytes(_profile_file(root, ref["path"]), ref[key], code, blob=blob)


# Registry selection is reviewed independently of the mutable release index.
# A registry entry is data, never permission to execute a request.
EXPERIMENTS_CONFIG = Path(__file__).parent / "experiments.json"
EXPERIMENTS_BLOB = "30cc96008f0e5a37ec67f41db345442a77861ca4e827543ec5e2e4c1aafbf0b8"


def load_experiment_registry():
    """Load the reviewed experiment index, rejecting unknown schemas and references."""
    doc = json.loads(_pinned_bytes(EXPERIMENTS_CONFIG, EXPERIMENTS_BLOB,
                                   "experiment_registry_digest", maximum=100_000))
    _fields(doc, "schema version historical_experiment experiments", "experiment_registry_schema")
    require(doc["schema"] == "experiment-registry"
            and type(doc["version"]) is int and doc["version"] == 1
            and isinstance(doc["experiments"], dict) and doc["experiments"],
            "experiment_registry_schema")
    entries = doc["experiments"]
    for ident, entry in entries.items():
        require(isinstance(ident, str) and ID.fullmatch(ident), "experiment_registry_entry")
        _fields(entry, "method profile git_blob_sha256", "experiment_registry_entry")
        require(isinstance(entry["method"], str) and ID.fullmatch(entry["method"])
                and isinstance(entry["profile"], str) and entry["profile"]
                and isinstance(entry["git_blob_sha256"], str)
                and HEX.fullmatch(entry["git_blob_sha256"]), "experiment_registry_entry")
    require(isinstance(doc["historical_experiment"], str)
            and doc["historical_experiment"] in entries, "experiment_registry_historical")
    return doc


def _load_validator_snapshot(snapshot, protocol_id, cohort, expected, provider_id):
    # The original snapshot is immutable historical evidence. Accept its exact
    # legacy identifier without rewriting the document or relaxing its pin.
    fields = "schema protocol_id providers models validators cohorts"
    if isinstance(snapshot, dict) and snapshot.get("schema") == "yggdrasil-validator-config-snapshot-v1":
        _fields(snapshot, fields, "historical_config_schema")
    else:
        _fields(snapshot, fields + " version", "historical_config_schema")
        require(snapshot["schema"] == "validator-config-snapshot"
                and type(snapshot["version"]) is int and snapshot["version"] == 1,
                "historical_config_schema")
    require(snapshot["protocol_id"] == protocol_id, "historical_config_schema")
    providers, models = parse_catalog(snapshot["providers"], snapshot["models"])
    validators = {ident: resolve_validator(providers, models, validator_id=ident,
                    protocol_id=protocol_id, **row)
                  for ident, row in snapshot["validators"].items()}
    cohorts = snapshot["cohorts"]
    require(set(cohorts) == {cohort} and tuple(cohorts[cohort]) == tuple(validators)
            and tuple(validators) == expected and set(providers) == {provider_id}
            and {v.model.id for v in validators.values()} == set(models),
            "historical_config_cohorts")
    return tuple(validators.values())


def load_experiment_profile(path, *, expected_blob, repository_root):
    """Read an explicitly selected, independently pinned experiment profile.

    The caller supplies the reviewed trust anchor, never the document itself.
    This loader does not authorize live execution or consult active settings.
    """
    try:
        require(isinstance(expected_blob, str) and HEX.fullmatch(expected_blob),
                "profile_digest")
        root = Path(repository_root).resolve()
        doc = json.loads(_pinned_bytes(_profile_file(root, path), expected_blob,
                                      "profile_digest"))
        if isinstance(doc, dict) and doc.get("stage") == "prospective":
            return _load_prospective_profile(root, doc, expected_blob)
        _fields(doc, "schema version experiment_id protocol_id scope preparation_schema inputs evidence "
                     "validators execution_policy", "profile_schema")
        require(doc["schema"] == "experiment-profile"
                and type(doc["version"]) is int and doc["version"] == 1
                and all(isinstance(doc[k], str) and doc[k] for k in
                        ("experiment_id", "protocol_id", "scope", "preparation_schema")),
                "profile_schema")
        inputs = _fields(doc["inputs"], "protocol tasks source_rights validator_snapshot infrastructure",
                         "profile_schema")
        evidence = _fields(doc["evidence"], "preparation history comparison assessment",
                           "profile_schema")
        cohort = _fields(doc["validators"], "cohort baseline additional", "profile_schema")
        require(all(isinstance(cohort[k], str) and cohort[k] for k in ("cohort", "baseline"))
                and isinstance(cohort["additional"], list) and cohort["additional"]
                and all(isinstance(v, str) and v for v in cohort["additional"]),
                "profile_validator_binding")
        expected = (cohort["baseline"], *cohort["additional"])
        require(len(expected) == len(set(expected)), "profile_validator_binding")
        limits = _fields(doc["execution_policy"], "provider_id spacing_seconds max_batch_seconds "
                         "reservation_margin max_daily_requests max_approval_seconds", "profile_schema")
        require(isinstance(limits["provider_id"], str) and limits["provider_id"]
                and all(type(v) is int and v > 0 for k, v in limits.items() if k != "provider_id"),
                "profile_resource_policy")

        baseline = _reference(root, inputs["protocol"], "baseline_protocol_digest")
        primary = _reference(root, inputs["tasks"], "task_snapshot_digest", blob=False)
        preparation = _reference(root, evidence["preparation"], "academic_evidence_digest")
        history = _reference(root, evidence["history"], "history_digest")
        comparison = _reference(root, evidence["comparison"], "research_comparison_digest")
        assessment = _reference(root, evidence["assessment"], "research_assessment_digest")
        rights = json.loads(_reference(root, inputs["source_rights"], "historical_config_digest"))
        snapshot = json.loads(_reference(root, inputs["validator_snapshot"], "historical_config_digest"))
        identity = WorkflowIdentity(**json.loads(_reference(
            root, inputs["infrastructure"], "historical_infrastructure_digest", blob=False)))
        report = json.loads(preparation)
        task_sha = inputs["tasks"]["sha256"]
        source_sha = rights["nodes_sha256"]
        require(isinstance(source_sha, str) and HEX.fullmatch(source_sha)
                and rights["primary_tasks_sha256"] == task_sha
                and report["source_sha256"] == source_sha, "profile_source_binding")

        # The pinned preparation report is the selection authority: exact task
        # IDs in their original order, never an implicit slice of the dataset.
        tasks = json.loads(primary)
        by_id = {t["task_id"]: t for t in tasks}
        selected = [t["task_id"] for t in report["tasks"]]
        require(len(by_id) == len(tasks) and selected
                and len(selected) == len(set(selected)) and set(selected) <= set(by_id),
                "profile_task_selection")
        policy = ExecutionPolicy(**limits, reserved_tokens=report["allocated_tokens"],
            minute_tokens=report["local_minute_tokens"], daily_tokens=report["local_daily_tokens"],
            max_requests=report["allocated_requests"], paid_budget=report["paid_budget"])
        validators = _load_validator_snapshot(snapshot, doc["protocol_id"],
                                              cohort["cohort"], expected, policy.provider_id)
        return ExperimentProfile(
            experiment_id=doc["experiment_id"], protocol_id=doc["protocol_id"], scope=doc["scope"],
            preparation_schema=doc["preparation_schema"], source_url=rights["source_url"],
            source_version=rights["release"], source_sha256=source_sha, task_sha256=task_sha,
            protocol_blob=inputs["protocol"]["git_blob_sha256"],
            preparation_blob=evidence["preparation"]["git_blob_sha256"],
            history_blob=evidence["history"]["git_blob_sha256"],
            comparison_blob=evidence["comparison"]["git_blob_sha256"],
            assessment_blob=evidence["assessment"]["git_blob_sha256"],
            history_path=evidence["history"]["path"], comparison_path=evidence["comparison"]["path"],
            assessment_path=evidence["assessment"]["path"], protocol_bytes=baseline, primary_bytes=primary,
            selected_tasks_bytes=encode([by_id[tid] for tid in selected]), preparation_bytes=preparation,
            history_bytes=history, comparison_bytes=comparison, assessment_bytes=assessment,
            validators=validators, baseline_validator=cohort["baseline"],
            new_validators=tuple(cohort["additional"]), policy=policy, historical_identity=identity)
    except ValidationError:
        raise
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
        raise ValidationError("profile_schema") from None


def _load_prospective_profile(root, doc, profile_blob):
    """Read a plan with exact inputs and requests, never future results."""
    _fields(doc, "schema version stage experiment_id protocol_id scope preparation_schema inputs "
                 "validators execution_policy preparation", "profile_schema")
    require(doc["schema"] == "experiment-profile" and type(doc["version"]) is int
            and doc["version"] == 1 and doc["stage"] == "prospective"
            and doc["preparation_schema"] == "experiment-preparation"
            and all(isinstance(doc[k], str) and ID.fullmatch(doc[k])
                    for k in ("experiment_id", "protocol_id", "scope")), "profile_schema")
    inputs = _fields(doc["inputs"], "protocol tasks source_rights validator_snapshot", "profile_schema")
    cohort = _fields(doc["validators"], "cohort ids", "profile_validator_binding")
    ids = cohort["ids"]
    require(isinstance(cohort["cohort"], str) and ID.fullmatch(cohort["cohort"])
            and isinstance(ids, list) and ids
            and all(isinstance(v, str) and ID.fullmatch(v) for v in ids)
            and len(ids) == len(set(ids)), "profile_validator_binding")
    limits = _fields(doc["execution_policy"], "provider_id reserved_tokens minute_tokens daily_tokens "
        "spacing_seconds max_batch_seconds max_requests reservation_margin paid_budget "
        "max_daily_requests max_approval_seconds", "profile_schema")
    require(isinstance(limits["provider_id"], str) and ID.fullmatch(limits["provider_id"])
            and type(limits["paid_budget"]) is int and limits["paid_budget"] == 0
            and all(type(v) is int and v > 0 for k, v in limits.items()
                    if k not in ("provider_id", "paid_budget")), "profile_resource_policy")
    policy = ExecutionPolicy(**limits)
    baseline = _reference(root, inputs["protocol"], "baseline_protocol_digest")
    primary = _reference(root, inputs["tasks"], "task_snapshot_digest", blob=False)
    rights = json.loads(_reference(root, inputs["source_rights"], "profile_rights_digest"))
    snapshot = json.loads(_reference(root, inputs["validator_snapshot"], "historical_config_digest"))
    report = _fields(doc["preparation"], "schema version mode experiment_id source_sha256 task_ids "
        "descriptor_count new_requests provider_calls canonical_changes execution_authorized", "prospective_preparation")
    task_sha = inputs["tasks"]["sha256"]
    source_sha = rights["nodes_sha256"]
    require(isinstance(source_sha, str) and HEX.fullmatch(source_sha)
            and rights["primary_tasks_sha256"] == task_sha
            and report["source_sha256"] == source_sha, "profile_source_binding")
    tasks = json.loads(primary)
    by_id = {t["task_id"]: t for t in tasks}
    selected = report["task_ids"]
    require(isinstance(selected, list) and selected and all(isinstance(t, str) for t in selected)
            and len(by_id) == len(tasks) and len(selected) == len(set(selected))
            and set(selected) <= set(by_id), "profile_task_selection")
    validators = _load_validator_snapshot(snapshot, doc["protocol_id"],
                                           cohort["cohort"], tuple(ids), policy.provider_id)
    preparation = encode(report)
    return ProspectiveProfile(
        experiment_id=doc["experiment_id"], protocol_id=doc["protocol_id"], scope=doc["scope"],
        preparation_schema=doc["preparation_schema"], source_url=rights["source_url"],
        source_version=rights["release"], source_sha256=source_sha, task_sha256=task_sha,
        protocol_blob=inputs["protocol"]["git_blob_sha256"],
        preparation_blob=digest(b"blob " + str(len(preparation)).encode() + b"\0" + preparation),
        protocol_bytes=baseline, primary_bytes=primary,
        selected_tasks_bytes=encode([by_id[tid] for tid in selected]), preparation_bytes=preparation,
        validators=validators, policy=policy, profile_blob=profile_blob)


def decode_historical_owner_approval(record):
    """Decode only the retired approval format for read-only historical replay.

    Return the original canonical hash separately. Never use a converted
    historical record as a new activation or execution authorization.
    """
    require(isinstance(record, dict) and set(record) == OWNER_APPROVAL_FIELDS
            and record.get("schema") == "yggdrasil-ygg046-owner-approval-v1",
            "historical_owner_approval")
    original_hash = digest(encode(record))
    decoded = dict(record, schema=OWNER_APPROVAL_SCHEMA, version=OWNER_APPROVAL_VERSION)
    validate_owner_approval_schema(decoded)
    return decoded, original_hash


def decode_historical_result(bundle, *, mode):
    """Read an exact legacy envelope without mutating its content-addressed source."""
    schemas = {"offline_mock": "yggdrasil-mock-results-v1",
               "academic_live": "yggdrasil-academic-live-results-v1",
               "academic_offline_rehearsal": "yggdrasil-academic-offline-results-v1"}
    require(isinstance(bundle, dict) and set(bundle) == RESULT_FIELDS | {"schema"}
            and mode in schemas and bundle.get("schema") == schemas[mode]
            and bundle.get("mode") == mode, "historical_result_schema")
    return result_envelope({k: v for k, v in bundle.items() if k != "schema"})
