import json
import tempfile
import unittest
from pathlib import Path

from auditor.manifests import load_profile, load_infrastructure
from auditor.models.context import ExecutionTrust
from data_paths import path_index, resolve_data_path
from validate_manifest import ROOT, blob_sha, sha


class TestDataPaths(unittest.TestCase):
    def test_historical_profiles_keep_independent_pins(self):
        for directory, profile_blob, infrastructure_sha in (
            ("wa-va-math-v2", "2250ec71a5d125cc57a1cee53be9f1d23a191f4fcc23595bf58b53e30344246f",
             None),
            ("wa-va-math-v2-batch-02", "a3f2674f4018e4186ae3858ff117d060532acf39d114c2020a4847e4fcb94c68",
             "d645422fc0f4346d024d8c6307761e0c7e2b4b8eb4f5eb401c41d04e761bed75"),
        ):
            with self.subTest(directory=directory):
                old = f"data/reviews/{directory}/profile.json"
                current = resolve_data_path(ROOT, old).relative_to(ROOT).as_posix()
                first = load_profile(old, expected_blob=profile_blob, repository_root=ROOT)
                second = load_profile(current, expected_blob=profile_blob, repository_root=ROOT)
                self.assertEqual(first, second)
                infrastructure = resolve_data_path(ROOT, f"data/reviews/{directory}/infrastructure.json")
                if infrastructure_sha is None:
                    raw = infrastructure.read_bytes()
                    self.assertEqual(blob_sha(raw), "4d4103e30a80230a2c757bbdb32b5d2d1c442aa973a70e8dba84c9514c7ba1ba")
                    infrastructure_sha = sha(raw)
                trust = ExecutionTrust(infrastructure, infrastructure_sha, profile_blob, "GROQ_API_KEY")
                _, journal, _ = load_infrastructure(trust)
                self.assertEqual(journal.profile_blob, profile_blob)

    def test_index_rejects_ambiguous_and_unsafe_aliases(self):
        for alias in ("data/current.json", "data/../secret", "/outside", "data\\old.json"):
            with self.subTest(alias=alias), self.assertRaises(ValueError):
                path_index({"generated": [{"path": "data/current.json", "previous_paths": [alias]}],
                            "evidence_objects": [], "research_objects": []})

    def test_resolution_rejects_unknown_collision_and_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "data").mkdir()
            current = root / "data/current.json"
            current.write_text("{}")
            index = {"data/old.json": "data/current.json", "data/current.json": "data/current.json"}
            self.assertEqual(resolve_data_path(root, "data/old.json", index=index), current)
            with self.assertRaisesRegex(ValueError, "unknown_data_path"):
                resolve_data_path(root, "data/missing.json", index=index)
            (root / "data/old.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "ambiguous_data_path"):
                resolve_data_path(root, "data/old.json", index=index)
            current.unlink()
            current.symlink_to(root / "outside.json")
            with self.assertRaisesRegex(ValueError, "unsafe_data_path"):
                resolve_data_path(root, "data/current.json", index=index)

    def test_present_manifest_never_falls_back_to_unregistered_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "data").mkdir()
            (root / "data/new.json").write_text("{}")
            manifest = {"generated": [], "evidence_objects": [], "research_objects": []}
            (root / "data/manifest.json").write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "unknown_data_path"):
                resolve_data_path(root, "data/new.json")
            (root / "data/manifest.json").write_text('{"generated":[],"generated":[]}')
            with self.assertRaisesRegex(ValueError, "duplicate_manifest_key"):
                resolve_data_path(root, "data/new.json")
