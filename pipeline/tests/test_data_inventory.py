"""Verify the public data inventory, independently of experiment execution."""
import json
import unittest

from data_paths import load_inventory, path_index, resolve_data_path
from pathlib import Path
from hashlib import sha256
from data_paths import MANIFEST

ROOT = Path(__file__).resolve().parents[2]


def sha(raw):
    return sha256(raw).hexdigest()


def blob_sha(raw):
    return sha(b"blob " + str(len(raw)).encode() + b"\0" + raw)
from experiment_storage import verify_experiment


class TestDataInventory(unittest.TestCase):
    def test_public_data_inventory(self):
        manifest, local = load_inventory(ROOT)
        experiments = [row for doc in local.values() for row in doc["artifacts"]]
        self.assertEqual(set(manifest), {"generated", "evidence_objects"})
        for manifest_path in local:
            with self.subTest(manifest=manifest_path):
                verify_experiment(ROOT, manifest_path)
        records = manifest["generated"] + manifest["evidence_objects"] + experiments
        index = path_index(manifest, experiments)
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
                path = resolve_data_path(ROOT, row["path"], index=index)
                self.assertLessEqual(path.stat().st_size, 20 * 1024 * 1024)
                raw = path.read_bytes()
                self.assertEqual(blob_sha(raw), row["git_blob_sha256"])
                if "sha256" in row:
                    self.assertEqual(sha(raw), row["sha256"])
                if "size_bytes" in row:
                    self.assertEqual(len(raw), row["size_bytes"])
                for alias in row.get("previous_paths", []) + ([row["original_path"]] if "original_path" in row else []):
                    self.assertEqual(resolve_data_path(ROOT, alias, index=index), path)
        self.assertEqual(set(index.values()), expected - metadata)
        self.assertEqual(len({row["git_blob_sha256"] for row in records}), len(records))


    def test_registered_experiment_inputs_load_offline(self):
        """Check registered bytes and compatibility, not execution authority."""
        from auditor.manifests import load_infrastructure, load_profile
        from auditor.models.context import ExecutionTrust

        _, local = load_inventory(ROOT)
        records = [row for doc in local.values() for row in doc["artifacts"]]
        profiles = {row["git_blob_sha256"]: row for row in records if row["role"] == "profile"}
        infrastructure = [row for row in records if row["role"] == "infrastructure"]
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
                inventory = local[row["path"].rsplit("/", 1)[0] + "/manifest.json"]
                revision = inventory["provenance"]["reviewed_revision"]
                _, journal, _ = load_infrastructure(trust, reviewed_revision=revision)
                self.assertEqual(journal.profile_blob, profile_blob)
                bound_profiles.add(profile_blob)
        self.assertEqual(bound_profiles, set(profiles))


if __name__ == "__main__":
    unittest.main()
