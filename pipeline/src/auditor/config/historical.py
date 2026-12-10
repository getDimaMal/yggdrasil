"""Pinned reconstructed pilot provenance, never active execution authority."""
import json
from pathlib import Path
from auditor.models.contracts import ValidationError
from auditor.models.integrity import digest, require
from auditor.models.context import WorkflowIdentity

HISTORICAL_CONFIG = Path(__file__).parents[1] / "config" / "historical_wa_va_v1.json"
HISTORICAL_SHA256 = "bf180d2d6dc60dcefd3bb4838f2282a7e44149908d8728815c60319e690889bc"

def load_historical_identity():
    """Read the pinned reconstructed provenance independently of active settings."""
    try:
        raw = HISTORICAL_CONFIG.read_bytes()
        require(digest(raw) == HISTORICAL_SHA256, "historical_infrastructure_digest")
        return WorkflowIdentity(**json.loads(raw))
    except (OSError, ValueError, TypeError):
        raise ValidationError("historical_infrastructure_read") from None

