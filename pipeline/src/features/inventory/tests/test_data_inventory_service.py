import json
import tempfile
import unittest
from pathlib import Path

from features.inventory import DataInventoryService


class TestDataInventoryService(unittest.TestCase):
    def test_index_rejects_ambiguous_and_unsafe_aliases(self):
        for alias in ("data/current.json", "data/../secret", "/outside", "data\\old.json"):
            with self.subTest(alias=alias), self.assertRaises(ValueError):
                DataInventoryService.build_path_index(
                    {
                        "generated": [{"path": "data/current.json", "previous_paths": [alias]}],
                        "evidence_objects": [],
                    }
                )

    def test_resolution_rejects_unknown_collision_and_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = DataInventoryService(root)
            (root / "data").mkdir()
            current = root / "data/current.json"
            current.write_text("{}")
            index = {"data/old.json": "data/current.json", "data/current.json": "data/current.json"}
            self.assertEqual(inventory.resolve_path("data/old.json", index=index), current)
            with self.assertRaisesRegex(ValueError, "unknown_data_path"):
                inventory.resolve_path("data/missing.json", index=index)
            (root / "data/old.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "ambiguous_data_path"):
                inventory.resolve_path("data/old.json", index=index)
            current.unlink()
            current.symlink_to(root / "outside.json")
            with self.assertRaisesRegex(ValueError, "unsafe_data_path"):
                inventory.resolve_path("data/current.json", index=index)

    def test_present_manifest_never_falls_back_to_unregistered_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = DataInventoryService(root)
            (root / "data").mkdir()
            (root / "data/new.json").write_text("{}")
            manifest = {"generated": [], "evidence_objects": []}
            (root / "data/manifest.json").write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "unknown_data_path"):
                inventory.resolve_path("data/new.json")
            (root / "data/manifest.json").write_text('{"generated":[],"generated":[]}')
            with self.assertRaisesRegex(ValueError, "duplicate_manifest_key"):
                inventory.resolve_path("data/new.json")
