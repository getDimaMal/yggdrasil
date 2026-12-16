import json
from uuid import UUID

import pytest
from core.data_contract import Rights, SourceContract, SourceFile, SourceVersion
from pydantic import ValidationError


def _row():
    return {
        "id": str(SourceContract.create_version_id("publisher", "2024")),
        "sourceKey": "publisher",
        "title": "Publisher",
        "version": "2024",
        "rights": {"license": None, "attribution": None, "restrictions": None, "reference": None},
        "files": [
            {"path": "export.jsonl", "url": "https://example.org/export.jsonl", "sha256": "a" * 64}
        ],
    }


def _file(path):
    return {"path": path, "url": "https://example.org/export.jsonl", "sha256": "a" * 64}


def test_source_version_round_trip_preserves_descriptors_and_rights():
    row = _row()
    row["files"].append(_file("目录/notes.json"))
    version = SourceVersion.model_validate_json(json.dumps(row))

    assert version.model_dump(mode="json", by_alias=True) == row
    assert SourceVersion.model_validate_json(version.model_dump_json(by_alias=True)) == version
    assert isinstance(version.files, tuple)
    assert all(isinstance(file, SourceFile) for file in version.files)
    assert version.rights.license is None
    assert version.title == "Publisher"


def test_version_can_register_metadata_without_acquired_files():
    version = SourceVersion(
        id=SourceContract.create_version_id("publisher", "2024"),
        sourceKey="publisher",
        title="Publisher",
        version="2024",
        rights=Rights(license=None, attribution=None, restrictions=None, reference=None),
        files=(),
    )
    assert version.model_dump(mode="json", by_alias=True)["files"] == []


@pytest.mark.parametrize(
    "change",
    [
        {"id": str(SourceContract.create_version_id("wrong", "2024"))},
        {"id": "8e2215df-be19-5801-99ee-52d2eee5834d"},  # Legacy source namespace.
        {"sourceKey": "other"},
        {"sourceKey": "Provider"},
        {"sourceKey": "../escape"},
        {"sourceKey": "con"},
        {"sourceKey": "x" * 256},
        {"sourceId": "8e2215df-be19-5801-99ee-52d2eee5834d"},
        {"title": " "},
        {"version": 2024},
        {"rights": {"license": None}},
        {"rights": None},
        {"rights": {"license": 2, "attribution": None, "restrictions": None, "reference": None}},
        {"files": None},
        {"extra": True},
    ],
)
def test_invalid_source_version(change):
    with pytest.raises(ValidationError):
        SourceVersion.model_validate_json(json.dumps(_row() | change))


@pytest.mark.parametrize("field", ["id", "sourceKey", "title", "version", "rights", "files"])
def test_source_version_requires_all_fields(field):
    row = _row()
    del row[field]
    with pytest.raises(ValidationError):
        SourceVersion.model_validate_json(json.dumps(row))


@pytest.mark.parametrize(
    "path",
    [
        "",
        " ",
        ".",
        "../escape",
        "a/../b",
        "/absolute",
        "//host/share",
        "a//b",
        "a/./b",
        "a/",
        "a\\b",
        "C:/file",
        "a:stream",
        "aux.txt",
        "d/con",
        "a.",
        "a ",
        "a?b",
        "d/\x00file",
        "x" * 256,
    ],
)
def test_rejects_unsafe_raw_paths(path):
    with pytest.raises(ValidationError):
        SourceFile.model_validate(_file(path))


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org/file",
        "file:///raw/file",
        "https:///file",
        "https://",
        "https://user@example.org/file",
        "https://user:pass@example.org/file",
        "https://example.org/file#part",
        "https://example.org/file#",
        "https://example.org:invalid/file",
        "https://example.org:0/file",
        "https://example.org:/file",
        "https://example.org:65536/file",
        "https://[malformed/file",
        "https://example.org/a b",
        "https://example.org/a\\b",
        "https://example.org/\x00file",
        " \nhttps://example.org/file",
    ],
)
def test_rejects_invalid_source_urls(url):
    with pytest.raises(ValidationError, match="invalid_source_url"):
        SourceFile.model_validate(_file("export.jsonl") | {"url": url})


def test_preserves_exact_https_url():
    url = "https://EXAMPLE.org:8443/path%20here?release=2024"
    file = SourceFile.model_validate(_file("export.jsonl") | {"url": url})
    assert file.url == url


@pytest.mark.parametrize(
    "sha256", ["a" * 63, "a" * 65, "A" * 64, "g" * 64, "a" * 63 + "\n", None, 25]
)
def test_rejects_invalid_sha256(sha256):
    with pytest.raises(ValidationError):
        SourceFile.model_validate(_file("export.jsonl") | {"sha256": sha256})


@pytest.mark.parametrize("field", ["path", "url", "sha256"])
def test_file_descriptor_requires_all_fields(field):
    file = _file("export.jsonl")
    del file[field]
    with pytest.raises(ValidationError):
        SourceFile.model_validate(file)


@pytest.mark.parametrize(
    ("paths", "error"),
    [
        (["a.json", "a.json"], "duplicate_raw_path"),
        (["A.json", "a.json"], "duplicate_raw_path"),
        (["é.json", "e\u0301.json"], "duplicate_raw_path"),
        (["archive", "archive/file.json"], "conflicting_raw_path"),
        (["archive/file.json", "archive"], "conflicting_raw_path"),
        (["Archive/a.json", "archive/b.json"], "conflicting_raw_path"),
    ],
)
def test_rejects_duplicate_or_conflicting_file_descriptors(paths, error):
    row = _row() | {"files": [_file(path) for path in paths]}
    with pytest.raises(ValidationError, match=error):
        SourceVersion.model_validate_json(json.dumps(row))


def test_invalid_identity_is_rejected_before_conflicting_files():
    row = _row() | {
        "id": str(SourceContract.create_version_id("other", "2024")),
        "files": [_file("a.json"), _file("A.json")],
    }
    with pytest.raises(ValidationError, match="invalid_source_version_id") as error:
        SourceVersion.model_validate_json(json.dumps(row))

    assert error.value.error_count() == 1
    assert error.value.errors()[0]["loc"] == ()


def test_preserves_old_version_id_for_same_source_key_and_release():
    assert SourceContract.create_version_id("learning-commons", "v1.17.0") == UUID(
        "40306506-10d8-55ae-83b7-64f9473afcac"
    )
