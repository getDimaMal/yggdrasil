import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from features.inventory import (
    DataInventoryService,
    ExperimentInventoryService,
    encode_stored_json,
    object_sha256,
)


class TestExperimentInventoryService(unittest.TestCase):
    def test_json_round_trip_and_digest_reproducibility(self):
        a = {"b": [1, True, None], "a": "λ"}
        b = {"a": "λ", "b": [1, True, None]}
        self.assertEqual(encode_stored_json(a), encode_stored_json(b))
        self.assertEqual(json.loads(encode_stored_json(a)), a)
        self.assertEqual(object_sha256(a), object_sha256(b))
        with self.assertRaises(ValueError):
            encode_stored_json({"invalid": float("nan")})

    def test_rejects_escaping_paths_and_invalid_roles(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = DataInventoryService(root)
            experiments = ExperimentInventoryService(inventory)
            owner = root / "data/studies/example/experiments/run"
            owner.mkdir(parents=True)
            data = b"{}"
            (owner / "result.json").write_bytes(data)
            pin = hashlib.sha256(data).hexdigest()
            for name in (
                "../outside.json",
                "/outside.json",
                "manifest.json",
                ".activation.json",
                "a/../b.json",
            ):
                with (
                    self.subTest(name=name),
                    self.assertRaisesRegex(ValueError, "invalid_artifact_path"),
                ):
                    experiments.finalize_inventory(
                        "example",
                        "run",
                        {name: ("result", pin)},
                        provenance={"revision": "fixture"},
                    )
            with self.assertRaisesRegex(ValueError, "invalid_artifact_role"):
                experiments.finalize_inventory(
                    "example",
                    "run",
                    {"result.json": ("invalid role", pin)},
                    provenance={"revision": "fixture"},
                )
            self.assertFalse((owner / "manifest.json").exists())
            self.assertEqual(list(owner.iterdir()), [owner / "result.json"])

    def test_local_manifest_cannot_register_other_domain(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = DataInventoryService(root)
            experiments = ExperimentInventoryService(inventory)
            owner = root / "data/studies/example/experiments/run"
            owner.mkdir(parents=True)
            raw = b"{}"
            (owner / "result.json").write_bytes(raw)
            doc = experiments.finalize_inventory(
                "example",
                "run",
                {"result.json": ("result", hashlib.sha256(raw).hexdigest())},
                provenance={"revision": "fixture"},
            )
            doc["artifacts"][0]["path"] = "data/studies/example/experiments/other/result.json"
            (owner / "manifest.json").write_bytes(encode_stored_json(doc))
            with self.assertRaisesRegex(ValueError, "invalid_experiment_owner"):
                inventory.load_inventory()

    def test_finalize_existing_directory_without_rewriting_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = DataInventoryService(root)
            experiments = ExperimentInventoryService(inventory)
            owner = root / "data/studies/example/experiments/run"
            owner.mkdir(parents=True)
            frozen = b'{"frozen": true}'
            result = encode_stored_json({"outcome": "provisional", "label": "λ"})
            (owner / "input.json").write_bytes(frozen)
            evidence = owner / "evidence"
            evidence.mkdir()
            result_path = evidence / "result.json"
            result_path.write_bytes(result)
            catalog = root / "data/manifest.json"
            original = b'{"generated":[],"evidence_objects":[]}\n'
            catalog.write_bytes(original)
            reviewed = {
                "input.json": ("input", hashlib.sha256(frozen).hexdigest()),
                "evidence/result.json": ("result", hashlib.sha256(result).hexdigest()),
            }
            manifest = owner / "manifest.json"
            (owner / "extra.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "unregistered_artifact"):
                experiments.finalize_inventory(
                    "example", "run", reviewed, provenance={"revision": "fixture"}
                )
            self.assertFalse(manifest.exists())
            (owner / "extra.json").unlink()
            (owner / "input.json").write_bytes(frozen + b" ")
            with self.assertRaisesRegex(ValueError, "artifact_reviewed_digest_mismatch"):
                experiments.finalize_inventory(
                    "example", "run", reviewed, provenance={"revision": "fixture"}
                )
            self.assertFalse(manifest.exists())
            self.assertEqual((owner / "input.json").read_bytes(), frozen + b" ")
            (owner / "input.json").write_bytes(frozen)
            doc = experiments.finalize_inventory(
                "example", "run", reviewed, provenance={"revision": "fixture"}
            )
            self.assertEqual(
                experiments.verify_inventory(manifest.relative_to(root).as_posix()), doc
            )
            self.assertEqual((owner / "input.json").read_bytes(), frozen)
            self.assertEqual(result_path.read_bytes(), result)
            self.assertEqual(
                inventory.resolve_path(result_path.relative_to(root).as_posix()), result_path
            )
            self.assertEqual(len(inventory.load_inventory()[1]), 1)
            self.assertEqual(catalog.read_bytes(), original)
            saved = manifest.read_bytes()
            with self.assertRaises(FileExistsError):
                experiments.finalize_inventory(
                    "example", "run", reviewed, provenance={"revision": "fixture"}
                )
            self.assertEqual(manifest.read_bytes(), saved)
            result_path.write_bytes(result + b" ")
            with self.assertRaisesRegex(ValueError, "artifact_blob_mismatch"):
                experiments.verify_inventory(manifest.relative_to(root).as_posix())
            result_path.write_bytes(result)
            (owner / "extra.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "unregistered_artifact"):
                experiments.verify_inventory(manifest.relative_to(root).as_posix())
