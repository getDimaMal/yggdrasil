import json
from uuid import UUID

import pytest
from core.data_contract import (
    Rights,
    SourceContract,
    SourceFile,
    SourceVersion,
    SourceVersionRelationship,
)
from core.file import FileService
from features.source.source_registry_service import SourceRegistryService

SCHEMAS = ("source-versions", "source-version-relationships")


def _version(key, label, rights, files=()):
    return SourceVersion(
        id=SourceContract.create_version_id(key, label),
        sourceKey=key,
        title=key.title(),
        version=label,
        rights=rights,
        files=files,
    )


def _relationship(upstream, downstream):
    return SourceVersionRelationship(
        id=SourceContract.create_relationship_id(upstream.id, downstream.id),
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
    original = _version("publisher", "2023", published_rights)
    files = (
        SourceFile(path="export.jsonl", url="https://example.org/export.jsonl", sha256="a" * 64),
        SourceFile(path="meta/notes.json", url="https://example.org/notes.json", sha256="b" * 64),
    )
    old = _version("provider", "v1.17.0", rights, files)
    current = _version("provider", "v2.0.0", rights)
    return [original, old, current], [_relationship(original, old)]


def test_read_registry_preserves_order_rights_files_and_provenance(tmp_path, records):
    _write(tmp_path, *records)
    service = SourceRegistryService(FileService(tmp_path))
    versions, relationships = records

    assert service.versions == tuple(versions)
    assert service.relationships == tuple(relationships)
    assert service.get_version(versions[1].id) == versions[1]
    assert service.select_version("provider", "v1.17.0") == versions[1]
    assert service.select_version("provider", "v2.0.0") == versions[2]
    assert not (tmp_path / "data/sources/sources.json").exists()


def test_empty_registry_and_unknown_source_version(tmp_path):
    _write(tmp_path, [], [])
    service = SourceRegistryService(FileService(tmp_path))
    missing = SourceContract.create_version_id("missing", "v1")

    assert service.versions == service.relationships == ()
    with pytest.raises(ValueError, match="unknown_source_version"):
        service.get_version(missing)
    with pytest.raises(ValueError, match="unknown_source"):
        service.select_version("missing", "v1")


def test_rejects_unknown_release_and_cross_source_selection(tmp_path, records):
    _write(tmp_path, *records)
    service = SourceRegistryService(FileService(tmp_path))

    with pytest.raises(ValueError, match="unknown_source_version"):
        service.select_version("publisher", "v1.17.0")
    with pytest.raises(ValueError, match="unknown_source_version"):
        service.select_version("provider", "V1.17.0")


@pytest.mark.parametrize("schema", SCHEMAS)
def test_missing_collection_is_rejected(tmp_path, schema):
    _write(tmp_path, [], [])
    (tmp_path / f"data/sources/{schema}.json").unlink()
    with pytest.raises(ValueError, match="missing_source_registry"):
        SourceRegistryService(FileService(tmp_path))


@pytest.mark.parametrize("raw", [b"{}", b'[{"id": 1}]', b'[{"id": 1, "id": 2}]', b"[NaN]", b"\xff"])
def test_rejects_invalid_json_or_schema(tmp_path, raw):
    _write(tmp_path, [], [])
    (tmp_path / "data/sources/source-versions.json").write_bytes(raw)
    with pytest.raises(ValueError):
        SourceRegistryService(FileService(tmp_path))


@pytest.mark.parametrize("collection", [0, 1])
def test_rejects_duplicate_records(tmp_path, records, collection):
    records[collection].append(records[collection][0])
    _write(tmp_path, *records)
    with pytest.raises(ValueError, match="duplicate_id"):
        SourceRegistryService(FileService(tmp_path))


def test_rejects_missing_relationship_endpoint(tmp_path, records):
    versions, relationships = records
    _write(tmp_path, [versions[0]], relationships)
    with pytest.raises(ValueError, match="unknown_relationship_endpoint"):
        SourceRegistryService(FileService(tmp_path))


def test_rejects_provenance_cycle(tmp_path, records):
    versions, relationships = records
    relationships.append(_relationship(versions[1], versions[0]))
    _write(tmp_path, versions, relationships)
    with pytest.raises(ValueError, match="relationship_cycle"):
        SourceRegistryService(FileService(tmp_path))


def test_rejects_tampered_version_id(tmp_path, records):
    _write(tmp_path, *records)
    path = tmp_path / "data/sources/source-versions.json"
    values = json.loads(path.read_bytes())
    values[0]["id"] = str(UUID("85f20762-1798-5594-a210-5000bc25865f"))
    path.write_text(json.dumps(values))
    with pytest.raises(ValueError, match="invalid_source_version_id"):
        SourceRegistryService(FileService(tmp_path))


def test_rejects_legacy_source_version_row(tmp_path):
    _write(tmp_path, [], [])
    row = {
        "id": str(SourceContract.create_version_id("publisher", "2024")),
        "sourceId": "8e2215df-be19-5801-99ee-52d2eee5834d",
        "version": "2024",
        "rights": {"license": None, "attribution": None, "restrictions": None, "reference": None},
    }
    (tmp_path / "data/sources/source-versions.json").write_text(json.dumps([row]))
    with pytest.raises(ValueError):
        SourceRegistryService(FileService(tmp_path))


@pytest.mark.parametrize("name", ["data", "data/sources", "data/sources/source-versions.json"])
def test_rejects_symlinked_registry(tmp_path, name):
    _write(tmp_path, [], [])
    path = tmp_path / name
    moved = tmp_path / "moved"
    path.rename(moved)
    path.symlink_to(moved, target_is_directory=moved.is_dir())
    with pytest.raises(ValueError, match="unsafe_data_path"):
        SourceRegistryService(FileService(tmp_path))


def test_resolve_registered_provider_release_without_creating_data(tmp_path, records):
    _write(tmp_path, *records)
    service = SourceRegistryService(FileService(tmp_path))
    old = service.resolve_version_path("provider", "v1.17.0")
    current = service.resolve_version_path("provider", "v2.0.0")

    assert old == tmp_path / "data/sources/provider-v1.17.0"
    assert current == tmp_path / "data/sources/provider-v2.0.0"
    assert not old.exists() and not current.exists()
    assert (
        service.resolve_version_path("publisher", "2023")
        == tmp_path / "data/sources/publisher-2023"
    )
    with pytest.raises(ValueError, match="unknown_source_version"):
        service.resolve_version_path("publisher", "v1.17.0")
    with pytest.raises(ValueError, match="unknown_source"):
        service.resolve_version_path("unregistered", "2023")


def test_rejects_flat_directory_collision_without_reinterpreting_keys(tmp_path, records):
    rights = records[0][0].rights
    # Both key/release pairs would produce the same directory name.
    a = _version("provider-math", "2024", rights)
    b = _version("provider", "math-2024", rights)
    assert a.id != b.id
    _write(tmp_path, [a, b], [])
    with pytest.raises(ValueError, match="conflicting_source_directory"):
        SourceRegistryService(FileService(tmp_path))


@pytest.mark.parametrize("release", ["versions.json", "version-relationships.json"])
def test_rejects_directory_colliding_with_registry_filename(tmp_path, records, release):
    version = _version("source", release, records[0][0].rights)
    _write(tmp_path, [version], [])
    with pytest.raises(ValueError, match="conflicting_source_directory"):
        SourceRegistryService(FileService(tmp_path))


@pytest.mark.parametrize(
    "label", ["../escape", "2023/2024", "2023 edition", "V1", "con", "x" * 256, "修订版", "x" * 247]
)
def test_unsupported_path_preserves_exact_release_label(tmp_path, records, label):
    versions, relationships = records
    version = _version("provider", label, versions[1].rights)
    versions.append(version)
    _write(tmp_path, versions, relationships)
    service = SourceRegistryService(FileService(tmp_path))

    assert service.select_version("provider", label).version == label
    with pytest.raises(ValueError, match="unsafe_source_version"):
        service.resolve_version_path("provider", label)


def test_literal_release_label_has_no_reserved_prefix(tmp_path, records):
    versions, relationships = records
    literal = _version("provider", "uuid-explicit", versions[1].rights)
    _write(tmp_path, [*versions, literal], relationships)
    service = SourceRegistryService(FileService(tmp_path))

    assert service.resolve_version_path("provider", literal.version) == (
        tmp_path / "data/sources/provider-uuid-explicit"
    )


@pytest.mark.parametrize("key", ["..", "a/b", "a\\b", "Provider", "con", "x" * 256])
def test_rejects_unsafe_source_key(tmp_path, records, key):
    _write(tmp_path, *records)
    service = SourceRegistryService(FileService(tmp_path))
    with pytest.raises(ValueError, match="unsafe_source_key"):
        service.resolve_version_path(key, "v1.17.0")


def test_rejects_symlinked_release_directory(tmp_path, records):
    _write(tmp_path, *records)
    destination = tmp_path / "outside"
    destination.mkdir()
    path = tmp_path / "data/sources/provider-v1.17.0"
    path.symlink_to(destination, target_is_directory=True)
    service = SourceRegistryService(FileService(tmp_path))
    with pytest.raises(ValueError, match="unsafe_data_path"):
        service.resolve_version_path("provider", "v1.17.0")


def test_rejects_release_directory_occupied_by_file(tmp_path, records):
    _write(tmp_path, *records)
    path = tmp_path / "data/sources/provider-v1.17.0"
    path.write_text("occupied")
    service = SourceRegistryService(FileService(tmp_path))
    with pytest.raises(ValueError, match="unsafe_data_path"):
        service.resolve_version_path("provider", "v1.17.0")


def test_rejects_registry_parent_replaced_with_file(tmp_path, records):
    _write(tmp_path, *records)
    service = SourceRegistryService(FileService(tmp_path))
    directory = tmp_path / "data/sources"
    directory.rename(tmp_path / "moved")
    directory.write_text("occupied")
    with pytest.raises(ValueError, match="unsafe_data_path"):
        service.resolve_version_path("provider", "v1.17.0")
