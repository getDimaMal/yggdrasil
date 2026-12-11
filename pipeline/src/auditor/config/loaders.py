"""Explicit bounded configuration readers and independent reviewed pins."""
import hashlib
import json
from pathlib import Path

from auditor.models.contracts import ValidationError
from auditor.models.integrity import digest, require, encode
from auditor.models.context import StoreConfiguration, WorkflowIdentity, ExperimentProfile, ExecutionPolicy
from auditor.models.catalog import parse_catalog, resolve_validator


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


HISTORICAL_CONFIG = Path(__file__).parents[4] / "data/reviews/manifests/wa-va-math-multi-agent-v1-infrastructure.json"
HISTORICAL_SHA256 = "1ba075b0aeec37197b915fa7c3442da9af6cca0b4bcb6b80d5e4092a3c69a900"

def load_historical_identity():
    """Read the pinned reconstructed provenance independently of active settings."""
    try:
        raw = HISTORICAL_CONFIG.read_bytes()
        require(digest(raw) == HISTORICAL_SHA256, "historical_infrastructure_digest")
        return WorkflowIdentity(**json.loads(raw))
    except (OSError, ValueError, TypeError):
        raise ValidationError("historical_infrastructure_read") from None


# Reviewed anchors of this explicitly selected historical research profile.
ROOT = Path(__file__).parents[4]
BASE = ROOT / "data/reviews/wa-va-math"
PROTOCOL = "wa-va-multi-agent-v1"
PROTOCOL_BLOB = "57f386462b17d9a568e3b361af921068e8d237ccb0fbde897c3c369be11a560e"
TASK_SHA = "c1b1c2f08822006b57bcb59502862e0d3a47d8458022c9f3e02b015b2cb97902"
SOURCE_SHA = "8ae4e62a17659116eebaf40d12d9f28d46be1487dfe357bd42a6c77368ed71f0"
VALIDATOR_CONFIG = ROOT / "data/reviews/manifests/wa-va-math-multi-agent-v1-config.json"
VALIDATOR_CONFIG_BLOB = "dd4ba2504f4308a13b61c4ab2dfe4455808d6a241dac55cd9f2abe9a8767c3ec"
EVIDENCE = ROOT / "data/reviews/manifests/wa-va-math-multi-agent-v1.json"
EVIDENCE_BLOB = "84aff04317c6644adde32292d3fa9d4b6bc63b9bb53ab0e001867089c6eb5cb5"
HISTORY_PATH = "data/reviews/wa-va-math/ai/wa_va_groq_pilot_v1.json"
HISTORY_BLOB = "4d1b72d650ce34c5ec5d8bff677242f17d4bff0acd42e7113b95cb6075c60def"
COMPARISON_PATH = "data/reviews/results/wa-va-math-multi-agent-v1.json"
COMPARISON_BLOB = "41d91d76c18c1809d405a3d2ed067dfcc7633ce911a4dc5461f11fb893b4c47e"
ASSESSMENT_PATH = "data/reviews/assessments/wa-va-math-multi-agent-v1.json"
ASSESSMENT_BLOB = "aed040c5d5499cca2c63b67e053fd8b09a9963932bcce6e6adb3e10053bfbc2e"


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


def _load_wa_va_validators():
    snapshot = _read_config(VALIDATOR_CONFIG, expected_blob=VALIDATOR_CONFIG_BLOB)
    if (not isinstance(snapshot, dict) or set(snapshot) != {
            "schema", "protocol_id", "providers", "models", "validators", "cohorts"}
            or snapshot["schema"] != "yggdrasil-validator-config-snapshot-v1"
            or snapshot["protocol_id"] != PROTOCOL):
        raise ValidationError("historical_config_schema")
    providers, models = parse_catalog(snapshot["providers"], snapshot["models"])
    validators = {ident: resolve_validator(providers, models, validator_id=ident,
                    protocol_id=snapshot["protocol_id"], **row)
                  for ident, row in snapshot["validators"].items()}
    cohorts = snapshot["cohorts"]
    if (set(cohorts) != {"pilot"} or
            tuple(cohorts["pilot"]) != tuple(validators) or
            tuple(validators) != ("groq", "groq_qwen", "groq_oss20") or
            set(providers) != {"groq"} or
            {v.model.id for v in validators.values()} != set(models)):
        raise ValidationError("historical_config_cohorts")
    return tuple(validators.values())


def load_wa_va_profile():
    """Load independently pinned evidence once; never grant execution authority."""
    baseline = _pinned_bytes(BASE / "protocol.json", PROTOCOL_BLOB, "baseline_protocol_digest")
    primary = _pinned_bytes(BASE / "primary_tasks.json", TASK_SHA, "task_snapshot_digest", blob=False)
    preparation = _pinned_bytes(EVIDENCE, EVIDENCE_BLOB, "academic_evidence_digest")
    history = _pinned_bytes(ROOT / HISTORY_PATH, HISTORY_BLOB, "history_digest")
    comparison = _pinned_bytes(ROOT / COMPARISON_PATH, COMPARISON_BLOB, "research_comparison_digest")
    assessment = _pinned_bytes(ROOT / ASSESSMENT_PATH, ASSESSMENT_BLOB, "research_assessment_digest")
    rights = _read_config(ROOT / "data/sources/learning-commons/wa-va-lc-v1.17.0.json",
        expected_blob="c01eafd5ce3e2625cdbb586f38516b37d93ff433386826c0cc8e7b41327c3993")
    require(rights["nodes_sha256"] == SOURCE_SHA and rights["primary_tasks_sha256"] == TASK_SHA,
            "profile_source_binding")
    report = json.loads(preparation)
    # The independent reviewed pin covers all report-derived resource values.
    policy = ExecutionPolicy("groq", report["allocated_tokens"], report["local_minute_tokens"],
        report["local_daily_tokens"], 61, 1100, report["allocated_requests"], 256,
        report["paid_budget"], 1000, 3600)
    return ExperimentProfile("wa-va-math-multi-agent-v1", PROTOCOL, "frozen_wa_va",
        "yggdrasil-groq-academic-preparation-v1", rights["source_url"],
        rights["release"], SOURCE_SHA, TASK_SHA, PROTOCOL_BLOB, EVIDENCE_BLOB, HISTORY_BLOB, COMPARISON_BLOB, ASSESSMENT_BLOB,
        HISTORY_PATH, COMPARISON_PATH, ASSESSMENT_PATH, baseline, primary,
        encode(json.loads(primary)[:4]), preparation, history, comparison, assessment,
        _load_wa_va_validators(), "groq", ("groq_qwen", "groq_oss20"), policy,
        load_historical_identity())
