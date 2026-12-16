"""Read and validate the source-owned registry without granting acquisition rights."""

from __future__ import annotations

import ntpath
import re
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from .data_inventory_service import DataInventoryService
from .inventory_utils import parse_json, without_symlinks

if TYPE_CHECKING:
    from core.data_contract import Source, SourceVersion

SOURCE_DIRECTORY = "data/sources"
SOURCE_KEY = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
RELEASE_DIRECTORY = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*")
VERSION_ID_PREFIX = "uuid-"


def _portable_name(value, pattern):
    return (
        isinstance(value, str)
        and len(value) <= 255
        and pattern.fullmatch(value) is not None
        and not ntpath.isreserved(value)
    )


def _release_directory(version):
    label = version.version
    if _portable_name(label, RELEASE_DIRECTORY) and not label.startswith(VERSION_ID_PREFIX):
        return label
    return VERSION_ID_PREFIX + str(version.id)


class SourceRegistryService:
    def __init__(self, data_inventory: DataInventoryService):
        # The protected historical runner imports Inventory without third-party packages.
        from core.data_contract import SourceService

        self._root = data_inventory.root.resolve()
        sources = self._read("sources")
        versions = self._read("source-versions")
        relationships = self._read("source-version-relationships")
        SourceService.validate(sources, versions, relationships)

        self._sources = {source.id: source for source in sources}
        self._versions = {version.id: version for version in versions}
        self._relationships = tuple(relationships)

    def _read(self, schema):
        from core.data_contract import validate_json_array

        path = without_symlinks(self._root, f"{SOURCE_DIRECTORY}/{schema}.json")
        if not path.is_file():
            raise ValueError("missing_source_registry")
        raw = path.read_bytes()
        # JSON parsing rejects duplicate object keys before typed validation.
        parse_json(raw)
        return validate_json_array(raw, schema=schema, version=1)

    @property
    def sources(self):
        return tuple(self._sources.values())

    @property
    def versions(self):
        return tuple(self._versions.values())

    @property
    def relationships(self):
        return self._relationships

    def get_source(self, source_id: UUID) -> Source:
        if source_id not in self._sources:
            raise ValueError("unknown_source")
        return self._sources[source_id]

    def get_version(self, version_id: UUID) -> SourceVersion:
        if version_id not in self._versions:
            raise ValueError("unknown_source_version")
        return self._versions[version_id]

    def select_version(self, source_id: UUID, release: str) -> SourceVersion:
        from core.data_contract import SourceService

        self.get_source(source_id)
        return self.get_version(SourceService.create_version_id(source_id, release))

    def resolve_version_path(self, source_key: str, release: str) -> Path:
        """Resolve the owning directory without creating it or implying publication."""
        from core.data_contract import SourceService

        if not _portable_name(source_key, SOURCE_KEY):
            raise ValueError("unsafe_source_key")
        version = self.select_version(SourceService.create_source_id(source_key), release)
        directory = f"{SOURCE_DIRECTORY}/{source_key}/{_release_directory(version)}"
        path = without_symlinks(self._root, directory)
        if any(part.exists() and not part.is_dir() for part in (path.parent, path)):
            raise ValueError("unsafe_data_path")
        return path
