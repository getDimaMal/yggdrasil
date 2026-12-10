"""Validated immutable identity of the journal storage target."""
from dataclasses import dataclass
import re
from pathlib import Path
from auditor.models.integrity import HEX, require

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
