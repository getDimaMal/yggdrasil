import json
from uuid import UUID

import pytest
from core.data_contract import (
    Rights,
    Source,
    SourceService,
    SourceVersion,
    SourceVersionRelationship,
)
from features.inventory import DataInventoryService, SourceRegistryService

SCHEMAS = ("sources", "source-versions", "source-version-relationships")


def _version(source, label, rights):
    return SourceVersion(
        id=SourceService.create_version_id(source.id, label),
        sourceId=source.id,
        version=label,
        rights=rights,
    )


def _relationship(upstream, downstream):
    return SourceVersionRelationship(
        id=SourceService.create_relationship_id(upstream.id, downstream.id),
        sourceId=upstream.id,
        targetId=downstream.id,
    )


def _write(root, *collections):
    directory = root / "data/sources"
    directory.mkdir(parents=True, exist_ok=True)
    for schema, collection in zip(SCHEMAS, collections, strict=True):
        raw = [record.model_dump(mode="json", by_alias=True) for record in collection]
        (directory / f"{schema}.json").write_text(json.dumps(raw), encoding="utf-8")


@pytest.fixture
def records():
    rights = Rights(license=None, attribution=None, restrictions=None, reference=None)
    published_rights = Rights(
        license="CC BY 4.0",
        attribution="Publisher",
        restrictions=None,
        reference="https://example.org/rights",
    )
    publisher = Source(id=SourceService.create_source_id("publisher"), title="Publisher")
    provider = Source(id=SourceService.create_source_id("provider"), title="Provider")
    original = _version(publisher, "2023", published_rights)
    old = _version(provider, "v1.17.0", rights)
    current = _version(provider, "v2.0.0", rights)
    return [publisher, provider], [original, old, current], [_relationship(original, old)]


def test_read_registry_preserves_order_rights_and_provenance(tmp_path, records):
    _write(tmp_path, *records)
    service = SourceRegistryService(DataInventoryService(tmp_path))
    sources, versions, relationships = records

    assert service.sources == tuple(sources)
    assert service.versions == tuple(versions)
    assert service.relationships == tuple(relationships)
    assert service.get_source(sources[1].id) == sources[1]
    assert service.get_version(versions[1].id) == versions[1]
    assert service.select_version(sources[1].id, "v1.17.0") == versions[1]
    assert service.select_version(sources[1].id, "v2.0.0") == versions[2]


def test_empty_registry_and_unknown_source_version(tmp_path):
    _write(tmp_path, [], [], [])
    service = SourceRegistryService(DataInventoryService(tmp_path))
    missing = SourceService.create_source_id("missing")

    assert service.sources == service.versions == service.relationships == ()
    with pytest.raises(ValueError, match="unknown_source"):
        service.get_source(missing)
    with pytest.raises(ValueError, match="unknown_source_version"):
        service.get_version(missing)
    with pytest.raises(ValueError, match="unknown_source"):
        service.select_version(missing, "v1")


def test_rejects_unknown_release_and_cross_source_selection(tmp_path, records):
    _write(tmp_path, *records)
    service = SourceRegistryService(DataInventoryService(tmp_path))

    with pytest.raises(ValueError, match="unknown_source_version"):
        service.select_version(records[0][0].id, "v1.17.0")
    with pytest.raises(ValueError, match="unknown_source_version"):
        service.select_version(records[0][1].id, "V1.17.0")


@pytest.mark.parametrize("schema", SCHEMAS)
def test_missing_collection_is_rejected(tmp_path, schema):
    _write(tmp_path, [], [], [])
    (tmp_path / f"data/sources/{schema}.json").unlink()
    with pytest.raises(ValueError, match="missing_source_registry"):
        SourceRegistryService(DataInventoryService(tmp_path))


@pytest.mark.parametrize("raw", [b"{}", b'[{"id": 1}]', b'[{"id": 1, "id": 2}]', b"[NaN]", b"\xff"])
def test_rejects_invalid_json_or_schema(tmp_path, raw):
    _write(tmp_path, [], [], [])
    (tmp_path / "data/sources/sources.json").write_bytes(raw)
    with pytest.raises(ValueError):
        SourceRegistryService(DataInventoryService(tmp_path))


@pytest.mark.parametrize("collection", [0, 1, 2])
def test_rejects_duplicate_records(tmp_path, records, collection):
    records[collection].append(records[collection][0])
    _write(tmp_path, *records)
    with pytest.raises(ValueError):
        SourceRegistryService(DataInventoryService(tmp_path))


def test_rejects_orphan_version(tmp_path, records):
    sources, versions, relationships = records
    _write(tmp_path, sources[:1], versions, relationships)
    with pytest.raises(ValueError, match="unknown_source"):
        SourceRegistryService(DataInventoryService(tmp_path))


def test_rejects_missing_relationship_endpoint(tmp_path, records):
    sources, versions, relationships = records
    _write(tmp_path, sources, [versions[0]], relationships)
    with pytest.raises(ValueError):
        SourceRegistryService(DataInventoryService(tmp_path))


def test_rejects_provenance_cycle(tmp_path, records):
    sources, versions, relationships = records
    relationships.append(_relationship(versions[1], versions[0]))
    _write(tmp_path, sources, versions, relationships)
    with pytest.raises(ValueError):
        SourceRegistryService(DataInventoryService(tmp_path))


def test_rejects_tampered_version_id(tmp_path, records):
    sources, versions, relationships = records
    _write(tmp_path, sources, versions, relationships)
    path = tmp_path / "data/sources/source-versions.json"
    values = json.loads(path.read_bytes())
    values[0]["id"] = str(UUID("85f20762-1798-5594-a210-5000bc25865f"))
    path.write_text(json.dumps(values))
    with pytest.raises(ValueError, match="invalid_source_version_id"):
        SourceRegistryService(DataInventoryService(tmp_path))


@pytest.mark.parametrize("name", ["data", "data/sources", "data/sources/sources.json"])
def test_rejects_symlinked_registry(tmp_path, name):
    _write(tmp_path, [], [], [])
    path = tmp_path / name
    moved = tmp_path / "moved"
    path.rename(moved)
    path.symlink_to(moved, target_is_directory=moved.is_dir())
    with pytest.raises(ValueError, match="unsafe_data_path"):
        SourceRegistryService(DataInventoryService(tmp_path))


def test_resolve_registered_provider_release_without_creating_data(tmp_path, records):
    _write(tmp_path, *records)
    service = SourceRegistryService(DataInventoryService(tmp_path))
    old = service.resolve_version_path("provider", "v1.17.0")
    current = service.resolve_version_path("provider", "v2.0.0")

    assert old == tmp_path / "data/sources/provider/v1.17.0"
    assert current == tmp_path / "data/sources/provider/v2.0.0"
    assert not old.exists() and not current.exists()
    assert (
        service.resolve_version_path("publisher", "2023")
        == tmp_path / "data/sources/publisher/2023"
    )
    with pytest.raises(ValueError, match="unknown_source_version"):
        service.resolve_version_path("publisher", "v1.17.0")
    with pytest.raises(ValueError, match="unknown_source"):
        service.resolve_version_path("unregistered", "2023")


@pytest.mark.parametrize(
    "label",
    ["../escape", "2023/2024", "2023 edition", "V1", "con", "x" * 256, "uuid-explicit", "修订版"],
)
def test_release_directory_fallback_preserves_exact_label(tmp_path, records, label):
    sources, versions, relationships = records
    version = _version(sources[1], label, versions[1].rights)
    versions.append(version)
    _write(tmp_path, sources, versions, relationships)
    service = SourceRegistryService(DataInventoryService(tmp_path))

    assert service.select_version(sources[1].id, label).version == label
    assert (
        service.resolve_version_path("provider", label)
        == tmp_path / "data/sources/provider" / f"uuid-{version.id}"
    )


def test_fallback_namespace_cannot_collide_with_literal_label(tmp_path, records):
    sources, versions, relationships = records
    original = _version(sources[1], "2023 edition", versions[1].rights)
    literal = _version(sources[1], f"uuid-{original.id}", versions[1].rights)
    _write(tmp_path, sources, [*versions, original, literal], relationships)
    service = SourceRegistryService(DataInventoryService(tmp_path))

    assert service.resolve_version_path(
        "provider", original.version
    ) != service.resolve_version_path("provider", literal.version)


@pytest.mark.parametrize("key", ["..", "a/b", "a\\b", "Provider", "con", "x" * 256])
def test_rejects_unsafe_source_key(tmp_path, records, key):
    _write(tmp_path, *records)
    service = SourceRegistryService(DataInventoryService(tmp_path))
    with pytest.raises(ValueError, match="unsafe_source_key"):
        service.resolve_version_path(key, "v1.17.0")


@pytest.mark.parametrize("name", ["provider", "provider/v1.17.0"])
def test_rejects_symlinked_release_directory(tmp_path, records, name):
    _write(tmp_path, *records)
    destination = tmp_path / "outside"
    destination.mkdir()
    path = tmp_path / "data/sources" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(destination, target_is_directory=True)
    service = SourceRegistryService(DataInventoryService(tmp_path))
    with pytest.raises(ValueError, match="unsafe_data_path"):
        service.resolve_version_path("provider", "v1.17.0")


@pytest.mark.parametrize("name", ["provider", "provider/v1.17.0"])
def test_rejects_release_directory_occupied_by_file(tmp_path, records, name):
    _write(tmp_path, *records)
    path = tmp_path / "data/sources" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text("occupied")
    service = SourceRegistryService(DataInventoryService(tmp_path))
    with pytest.raises(ValueError, match="unsafe_data_path"):
        service.resolve_version_path("provider", "v1.17.0")
