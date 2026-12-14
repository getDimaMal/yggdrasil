"""Verify the public data inventory, independently of experiment execution."""

import unittest
from hashlib import sha256
from pathlib import Path

from features.inventory import MANIFEST, DataInventoryService, ExperimentInventoryService

ROOT = Path(__file__).resolve().parents[2]


def sha(raw):
    return sha256(raw).hexdigest()


def blob_sha(raw):
    return sha(b"blob " + str(len(raw)).encode() + b"\0" + raw)


class TestDataInventory(unittest.TestCase):
    def test_public_data_inventory(self):
        inventory = DataInventoryService(ROOT)
        experiments_service = ExperimentInventoryService(inventory)
        manifest, local = inventory.load_inventory()
        experiments = [row for doc in local.values() for row in doc["artifacts"]]
        self.assertEqual(set(manifest), {"generated", "evidence_objects"})
        for manifest_path in local:
            with self.subTest(manifest=manifest_path):
                experiments_service.verify_inventory(manifest_path)
        records = manifest["generated"] + manifest["evidence_objects"] + experiments
        index = inventory.build_path_index(manifest, experiments)
        documentation = {"data/README.md"}
        metadata = {MANIFEST, *local}
        expected = metadata | {row["path"] for row in records}
        self.assertTrue(documentation.isdisjoint(expected))
        entries = list((ROOT / "data").rglob("*"))
        self.assertFalse(any(path.is_symlink() for path in entries))
        actual = {path.relative_to(ROOT).as_posix() for path in entries if path.is_file()}
        self.assertEqual(actual, expected | documentation)
        for row in records:
            with self.subTest(path=row["path"]):
                path = inventory.resolve_path(row["path"], index=index)
                self.assertLessEqual(path.stat().st_size, 20 * 1024 * 1024)
                raw = path.read_bytes()
                self.assertEqual(blob_sha(raw), row["git_blob_sha256"])
                if "sha256" in row:
                    self.assertEqual(sha(raw), row["sha256"])
                if "size_bytes" in row:
                    self.assertEqual(len(raw), row["size_bytes"])
                for alias in row.get("previous_paths", []) + (
                    [row["original_path"]] if "original_path" in row else []
                ):
                    self.assertEqual(inventory.resolve_path(alias, index=index), path)
        self.assertEqual(set(index.values()), expected - metadata)
        self.assertEqual(len({row["git_blob_sha256"] for row in records}), len(records))


if __name__ == "__main__":
    unittest.main()
