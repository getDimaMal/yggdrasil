"""Verify the public data inventory, independently of experiment execution."""

from hashlib import file_digest, sha256
from pathlib import Path

from core.file import FileService
from features.auditor import ExperimentInventoryService
from features.source import SourceService

ROOT = Path(__file__).resolve().parents[2]


def sha(raw):
    return sha256(raw).hexdigest()


def blob_sha(raw):
    return sha(b"blob " + str(len(raw)).encode() + b"\0" + raw)


def test_public_data_inventory(subtests):
    files = FileService(ROOT)
    inventory = ExperimentInventoryService(files)
    local = inventory.load_inventory()
    records = [row for doc in local.values() for row in doc["artifacts"]]

    for manifest_path in local:
        with subtests.test(manifest=manifest_path):
            inventory.verify_inventory(manifest_path)

    index = inventory.load_path_index()
    documentation = {"data/README.md"}
    registries = {
        "data/sources/source-versions.json",
        "data/sources/source-version-relationships.json",
    }
    source = SourceService(files)
    source_raw = set()
    for version in source.versions:
        try:
            directory = source.resolve_version_path(version.source_key, version.version)
        except ValueError as error:
            if str(error) != "unsafe_source_version":
                raise
            continue
        for file in version.files:
            raw_path = (directory / "raw" / file.path).relative_to(ROOT).as_posix()
            path = files.resolve_path(raw_path)
            if not path.exists():
                continue
            with files.open_read(raw_path) as stream:
                assert file_digest(stream, "sha256").hexdigest() == file.sha256
            source_raw.add(raw_path)

    metadata = set(local)
    expected = metadata | {row["path"] for row in records}
    assert (documentation | registries).isdisjoint(expected)
    entries = list((ROOT / "data").rglob("*"))
    assert not any(path.is_symlink() for path in entries)
    actual = {path.relative_to(ROOT).as_posix() for path in entries if path.is_file()}
    assert actual == expected | documentation | registries | source_raw

    for row in records:
        with subtests.test(path=row["path"]):
            path = inventory.resolve_path(row["path"], index=index)
            assert path.stat().st_size <= 20 * 1024 * 1024
            raw = path.read_bytes()
            assert blob_sha(raw) == row["git_blob_sha256"]
            if "sha256" in row:
                assert sha(raw) == row["sha256"]
            if "size_bytes" in row:
                assert len(raw) == row["size_bytes"]
            for alias in row.get("previous_paths", []) + (
                [row["original_path"]] if "original_path" in row else []
            ):
                assert inventory.resolve_path(alias, index=index) == path

    assert set(index.values()) == expected - metadata
    assert len({row["git_blob_sha256"] for row in records}) == len(records)
