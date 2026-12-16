"""Verify the public data inventory, independently of experiment execution."""

from hashlib import sha256
from pathlib import Path

from features.inventory import (
    DataInventoryService,
    ExperimentInventoryService,
    SourceRegistryService,
)

ROOT = Path(__file__).resolve().parents[5]


def sha(raw):
    return sha256(raw).hexdigest()


def blob_sha(raw):
    return sha(b"blob " + str(len(raw)).encode() + b"\0" + raw)


def test_public_data_inventory(subtests):
    inventory = DataInventoryService(ROOT)
    experiments_service = ExperimentInventoryService(inventory)
    local = inventory.load_inventory()
    records = [row for doc in local.values() for row in doc["artifacts"]]

    for manifest_path in local:
        with subtests.test(manifest=manifest_path):
            experiments_service.verify_inventory(manifest_path)

    index = inventory.load_path_index()
    documentation = {"data/README.md"}
    registries = {
        "data/sources/sources.json",
        "data/sources/source-versions.json",
        "data/sources/source-version-relationships.json",
    }
    SourceRegistryService(inventory)
    metadata = set(local)
    expected = metadata | {row["path"] for row in records}
    assert (documentation | registries).isdisjoint(expected)
    entries = list((ROOT / "data").rglob("*"))
    assert not any(path.is_symlink() for path in entries)
    actual = {path.relative_to(ROOT).as_posix() for path in entries if path.is_file()}
    assert actual == expected | documentation | registries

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
