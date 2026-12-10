"""Explicit bounded, duplicate-safe JSON loading for pinned configuration."""
import hashlib
import json
from auditor.models.contracts import ValidationError

def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError("config_duplicate_key")
        result[key] = value
    return result


def _read_config(path, *, expected_blob=None):
    try:
        raw = path.read_bytes()
        if not 0 < len(raw) <= 100_000:
            raise ValidationError("config_size")
        if expected_blob is not None:
            actual = hashlib.sha256(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
            if actual != expected_blob:
                raise ValidationError("historical_config_digest")
        return json.loads(raw, object_pairs_hook=_unique_object)
    except ValidationError:
        raise
    except (OSError, ValueError, TypeError):
        raise ValidationError("config_read") from None
