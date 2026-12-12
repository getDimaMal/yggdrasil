"""Verify the public data inventory, independently of experiment execution."""
import json
import unittest

from validate_manifest import MANIFEST, ROOT

EXPERIMENT_FILES = {
    "profile.json", "protocol.json", "tasks.json",
    "source-rights.json", "infrastructure.json",
}


class TestDataInventory(unittest.TestCase):
    def test_public_data_inventory(self):
        manifest = json.loads((ROOT / MANIFEST).read_bytes())
        expected = {MANIFEST} | {
            row["path"] for row in manifest["generated"] + manifest["evidence_objects"]
        }
        data = ROOT / "data"
        entries = list(data.rglob("*"))
        self.assertFalse(any(path.is_symlink() for path in entries))

        for profile in (data / "reviews").glob("*/profile.json"):
            expected.update(
                (profile.parent / name).relative_to(ROOT).as_posix()
                for name in EXPERIMENT_FILES
            )

        actual = {path.relative_to(ROOT).as_posix() for path in entries if path.is_file()}
        self.assertEqual(actual, expected)
        self.assertTrue(all((ROOT / path).stat().st_size <= 20 * 1024 * 1024
                            for path in actual))


if __name__ == "__main__":
    unittest.main()
