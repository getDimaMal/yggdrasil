"""Read and validate the source-owned registry without granting acquisition rights."""

from __future__ import annotations

import ntpath
import re
from pathlib import Path
from uuid import UUID

from core.data_contract import SourceContract, SourceVersion, validate_json_array
from core.file import FileService

SOURCE_DIRECTORY = "data/sources"
RELEASE_DIRECTORY = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*")


def _version_directory(version):
    label = version.version
    directory = f"{version.source_key}-{label}"
    if len(directory) > 255 or not RELEASE_DIRECTORY.fullmatch(label) or ntpath.isreserved(label):
        return None
    return directory


def _validate_version_directories(versions):
    directories = {"source-versions.json", "source-version-relationships.json"}
    for version in versions:
        directory = _version_directory(version)
        if directory is None:
            continue
        if directory in directories:
            raise ValueError("conflicting_source_directory")
        directories.add(directory)


class SourceRegistryService:
    def __init__(self, files: FileService):
        self._files = files
        versions = self._read("source-versions", version=2)
        relationships = self._read("source-version-relationships", version=1)
        SourceContract.validate(versions, relationships)
        _validate_version_directories(versions)

        self._versions = {version.id: version for version in versions}
        self._source_keys = {version.source_key for version in versions}
        self._relationships = tuple(relationships)

    def _read(self, schema, *, version):
        path = f"{SOURCE_DIRECTORY}/{schema}.json"
        if not self._files.resolve_path(path).is_file():
            raise ValueError("missing_source_registry")
        raw = self._files.read_bytes(path)
        # JSON parsing rejects duplicate object keys before typed validation.
        FileService.parse_json(raw)
        return validate_json_array(raw, schema=schema, version=version)

    @property
    def versions(self):
        return tuple(self._versions.values())

    @property
    def relationships(self):
        return self._relationships

    def get_version(self, version_id: UUID) -> SourceVersion:
        if version_id not in self._versions:
            raise ValueError("unknown_source_version")
        return self._versions[version_id]

    def select_version(self, source_key: str, release: str) -> SourceVersion:
        version_id = SourceContract.create_version_id(source_key, release)
        if source_key not in self._source_keys:
            raise ValueError("unknown_source")
        return self.get_version(version_id)

    def version_directory(self, source_key: str, release: str) -> str:
        """Return the validated root-relative release directory."""
        version = self.select_version(source_key, release)
        directory = _version_directory(version)
        if directory is None:
            raise ValueError("unsafe_source_version")
        relative = f"{SOURCE_DIRECTORY}/{directory}"
        path = self._files.resolve_path(relative)
        if any(part.exists() and not part.is_dir() for part in (path.parent, path)):
            raise ValueError("unsafe_data_path")
        return relative

    def resolve_version_path(self, source_key: str, release: str) -> Path:
        return self._files.resolve_path(self.version_directory(source_key, release))
