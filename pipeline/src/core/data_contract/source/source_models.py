import ntpath
import re
from pathlib import PurePosixPath
from unicodedata import normalize
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import UUID5, Field, field_validator, model_validator

from ..data_contract_model import DataContractModel, NonBlank
from ..data_contract_utils import PROJECT_NAMESPACE, create_id, create_relationship_id

SOURCE_KEY = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def create_source_id(key: str) -> UUID:
    """Derive the stable source namespace without a separate source record."""
    identity = create_id(PROJECT_NAMESPACE, key, error="empty_source_key")
    if len(key) > 255 or not SOURCE_KEY.fullmatch(key) or ntpath.isreserved(key):
        raise ValueError("unsafe_source_key")
    return identity


class Rights(DataContractModel):
    license: NonBlank | None
    attribution: NonBlank | None
    restrictions: NonBlank | None
    reference: NonBlank | None


class SourceFile(DataContractModel):
    path: NonBlank
    url: NonBlank
    sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")

    @field_validator("path")
    @classmethod
    def validate_path(cls, value):
        path = PurePosixPath(value)
        if (
            path.is_absolute()
            or str(path) != value
            or value == "."
            or ":" in value
            or any(
                part == ".." or len(part.encode("utf-8")) > 255 or ntpath.isreserved(part)
                for part in path.parts
            )
            or "\\" in value
        ):
            raise ValueError("unsafe_raw_path")
        return value

    @field_validator("url")
    @classmethod
    def validate_url(cls, value):
        if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("invalid_source_url")
        try:
            url = urlsplit(value)
            port = url.port
        except ValueError as error:
            raise ValueError("invalid_source_url") from error
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or "#" in value
            or "\\" in value
            or port == 0
            or url.netloc.endswith(":")
        ):
            raise ValueError("invalid_source_url")
        return value


class SourceVersion(DataContractModel):
    id: UUID5
    source_key: NonBlank = Field(alias="sourceKey")
    title: NonBlank
    version: NonBlank
    rights: Rights
    files: tuple[SourceFile, ...]

    @staticmethod
    def create_id(source_key: str, version: str) -> UUID:
        return create_id(create_source_id(source_key), version, error="empty_version")

    @model_validator(mode="after")
    def validate_identity(self):
        if self.id != self.create_id(self.source_key, self.version):
            raise ValueError("invalid_source_version_id")
        return self

    @staticmethod
    def _path_key(parts):
        return tuple(normalize("NFC", part).casefold() for part in parts)

    @model_validator(mode="after")
    def validate_files(self):
        prefixes = {}
        paths = set()
        for file in self.files:
            parts = PurePosixPath(file.path).parts
            key = self._path_key(parts)
            if key in paths:
                raise ValueError("duplicate_raw_path")
            paths.add(key)
            for length in range(1, len(parts) + 1):
                prefix = parts[:length]
                if prefixes.setdefault(key[:length], prefix) != prefix:
                    raise ValueError("conflicting_raw_path")

        if any(key[:length] in paths for key in paths for length in range(1, len(key))):
            raise ValueError("conflicting_raw_path")
        return self


class SourceVersionRelationship(DataContractModel):
    id: UUID5
    source_id: UUID5 = Field(alias="sourceId")
    target_id: UUID5 = Field(alias="targetId")

    @staticmethod
    def create_id(source_id: UUID, target_id: UUID) -> UUID:
        return create_relationship_id("source-version-relationship", source_id, target_id)

    @model_validator(mode="after")
    def validate_identity(self):
        if self.source_id == self.target_id:
            raise ValueError("self_relationship")
        if self.id != self.create_id(self.source_id, self.target_id):
            raise ValueError("invalid_relationship_id")
        return self
