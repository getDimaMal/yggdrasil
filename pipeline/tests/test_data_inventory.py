"""Verify the public data inventory, independently of experiment execution."""
import json
import re
import unittest

from data_paths import path_index, resolve_data_path
from validate_manifest import MANIFEST, ROOT, blob_sha, sha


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
                if "sha256" in row:
                    self.assertEqual(sha(raw), row["sha256"])
                if "size_bytes" in row:
                    self.assertEqual(len(raw), row["size_bytes"])
                if "historical_encoding" in row:
                    historical = row["historical_encoding"]
                    self.assertIn(historical["format"], {"json-spaced-v1", "json-compact-lf-v1"})
                    # Preserve string escapes and numeric tokens, not merely parsed values.
                    tokens = re.findall(rb'"(?:\\.|[^"\\])*"|[{}\[\],:]|[^\s{}\[\],:]+', raw)
                    if historical["format"] == "json-spaced-v1":
                        original = b"".join(t + b" " if t in (b",", b":") else t for t in tokens)
                    else:
                        original = b"".join(tokens) + b"\n"
                    self.assertEqual(json.loads(original), json.loads(raw))
                    self.assertEqual(len(original), historical["size_bytes"])
                    self.assertEqual(sha(original), historical["sha256"])
                    self.assertEqual(blob_sha(original), historical["git_blob_sha256"])
                for alias in row.get("previous_paths", []) + ([row["original_path"]] if "original_path" in row else []):
                    self.assertEqual(resolve_data_path(ROOT, alias, index=index), path)
        self.assertEqual(set(index.values()), expected - {MANIFEST})
        self.assertEqual(len({row["git_blob_sha256"] for row in records}), len(records))


    def test_registered_experiment_inputs_load_offline(self):
        """Check registered bytes and compatibility, not execution authority."""
        from auditor.manifests import load_infrastructure, load_profile
        from auditor.models.context import ExecutionTrust

        manifest = json.loads((ROOT / MANIFEST).read_bytes())
        records = manifest["research_objects"]
        profiles = {row["git_blob_sha256"]: row for row in records if row["role"] == "profile"}
        infrastructure = [row for row in records if row["role"] == "infrastructure"]
        self.assertTrue(profiles, "Missing registered experiment profiles")
        bound_profiles = set()
        for row in infrastructure:
            with self.subTest(path=row["path"]):
                path = resolve_data_path(ROOT, row["path"])
                raw = path.read_bytes()
                self.assertEqual(blob_sha(raw), row["git_blob_sha256"])
                profile_blob = json.loads(raw)["profile_blob"]
                self.assertIn(profile_blob, profiles)
                profile_row = profiles[profile_blob]
                profile = load_profile(profile_row["path"], expected_blob=profile_blob,
                                       repository_root=ROOT)
                for alias in profile_row.get("previous_paths", []):
                    self.assertEqual(load_profile(alias, expected_blob=profile_blob,
                                                  repository_root=ROOT), profile)
                # The inventory pins Git blobs. Derive a raw digest only after
                # verifying that blob for this offline compatibility check.
                # This does not establish independent live execution authority.
                trust = ExecutionTrust(path, sha(raw), profile_blob,
                                       profile.validators[0].provider.credential_ref)
                _, journal, _ = load_infrastructure(trust)
                self.assertEqual(journal.profile_blob, profile_blob)
                bound_profiles.add(profile_blob)
        self.assertEqual(bound_profiles, set(profiles))


if __name__ == "__main__":
    unittest.main()
