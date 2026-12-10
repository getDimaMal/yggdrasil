"""Explicit reviewed journal target loader; configuration is not execution authority."""
import json
from pathlib import Path
from auditor.models.contracts import ValidationError
from auditor.models.integrity import digest, require
from auditor.models.storage import StoreConfiguration

# Review pin for the current deployment; changing the target requires review,
# not merely editing a manifest or passing a different remote to a runner.
CONFIG = Path(__file__).parents[1] / "config" / "storage.json"
CONFIG_SHA256 = "adbe94d80d6e11f27fa3d50442e659d78dac7c5c00e7cd4f5cf3be9bbdba3bf2"

def load_storage_configuration():
    """Explicitly read the reviewed target; no arbitrary path or remote override."""
    try:
        raw = CONFIG.read_bytes()
        require(digest(raw) == CONFIG_SHA256, "storage_config_digest")
        return StoreConfiguration(**json.loads(raw))
    except (OSError, ValueError, TypeError):
        raise ValidationError("storage_config_read") from None

