"""Explicit bounded configuration readers and independent reviewed pins."""
import hashlib
import json
from pathlib import Path

from auditor.models.contracts import ValidationError
from auditor.models.integrity import digest, require
from auditor.models.context import StoreConfiguration, WorkflowIdentity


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
