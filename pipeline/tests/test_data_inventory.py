"""Verify the public data inventory, independently of experiment execution."""
import json
import unittest

from data_paths import path_index, resolve_data_path
from validate_manifest import MANIFEST, ROOT, blob_sha


class TestDataInventory(unittest.TestCase):
    def test_public_data_inventory(self):
        manifest = json.loads((ROOT / MANIFEST).read_bytes())
        records = manifest["generated"] + manifest["evidence_objects"] + manifest["research_objects"]
        index = path_index(manifest)
        documentation = {"data/README.md"}
        expected = {MANIFEST} | {row["path"] for row in records}
        self.assertTrue(documentation.isdisjoint(expected))
        entries = list((ROOT / "data").rglob("*"))
        self.assertFalse(any(path.is_symlink() for path in entries))
        actual = {path.relative_to(ROOT).as_posix() for path in entries if path.is_file()}
        self.assertEqual(actual, expected | documentation)
        for row in records:
            with self.subTest(path=row["path"]):
                path = resolve_data_path(ROOT, row["path"], index=index)
                self.assertLessEqual(path.stat().st_size, 20 * 1024 * 1024)
                raw = path.read_bytes()
                self.assertEqual(blob_sha(raw), row["git_blob_sha256"])
                if "size_bytes" in row:
                    self.assertEqual(len(raw), row["size_bytes"])
                for alias in row.get("previous_paths", []) + ([row["original_path"]] if "original_path" in row else []):
                    self.assertEqual(resolve_data_path(ROOT, alias, index=index), path)
        self.assertEqual(set(index.values()), expected - {MANIFEST})
        self.assertEqual(len({row["git_blob_sha256"] for row in records}), len(records))


if __name__ == "__main__":
    unittest.main()
