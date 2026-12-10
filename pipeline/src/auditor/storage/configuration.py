"""Validated exact Git target, supplied by trusted composition, never launch input."""
from dataclasses import dataclass
import json
import re
from pathlib import Path
from auditor.contracts import ValidationError
from auditor.integrity import HEX, digest, require

# Review pin for the current deployment; changing the target requires review,
# not merely editing a manifest or passing a different remote to a runner.
CONFIG = Path(__file__).parents[1] / "config" / "storage.json"
CONFIG_SHA256 = "adbe94d80d6e11f27fa3d50442e659d78dac7c5c00e7cd4f5cf3be9bbdba3bf2"


@dataclass(frozen=True)
class StoreConfiguration:
    remote: str | Path
    ref: str
    genesis: str
    read_only: bool = False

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


def load_storage_configuration():
    """Explicitly read the reviewed target; no arbitrary path or remote override."""
    try:
        raw = CONFIG.read_bytes()
        require(digest(raw) == CONFIG_SHA256, "storage_config_digest")
        return StoreConfiguration(**json.loads(raw))
    except (OSError, ValueError, TypeError):
        raise ValidationError("storage_config_read") from None
