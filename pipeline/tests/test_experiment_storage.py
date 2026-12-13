import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from data_paths import load_inventory, resolve_data_path
from experiment_storage import (export_experiment, finalize_experiment, object_sha256,
                                stored_json, verify_experiment)


class TestExperimentStorage(unittest.TestCase):
    def test_local_export_does_not_change_root_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "data").mkdir()
            catalog = root / "data/manifest.json"
            original = b'{"generated":[],"evidence_objects":[]}\n'
            catalog.write_bytes(original)
            pinned = b'{"frozen":true}'
            data = {"inputs.json": ("input", pinned),
                    "evidence/result.json": ("result", {"z": 2, "a": "λ"})}
            owner = "data/studies/example/experiments/run-001/"
            doc = export_experiment(root, "example", "run-001", data,
                                    provenance={"revision": "fixture"})
            self.assertEqual(catalog.read_bytes(), original)
            self.assertEqual((root / (owner + "inputs.json")).read_bytes(), pinned)
            result = root / (owner + "evidence/result.json")
            self.assertEqual(result.read_bytes(), b'{\n  "a": "\xce\xbb",\n  "z": 2\n}\n')
            self.assertEqual(resolve_data_path(root, owner + "evidence/result.json"), result)
            self.assertEqual(verify_experiment(root, owner + "manifest.json"), doc)
            self.assertEqual(len(load_inventory(root)[1]), 1)
            with self.assertRaises(FileExistsError):
                export_experiment(root, "example", "run-001", data,
                                  provenance={"revision": "fixture"})
            result.write_bytes(result.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "artifact_blob_mismatch"):
                verify_experiment(root, owner + "manifest.json")

    def test_json_round_trip_and_digest_reproducibility(self):
        a = {"b": [1, True, None], "a": "λ"}
        b = {"a": "λ", "b": [1, True, None]}
        self.assertEqual(stored_json(a), stored_json(b))
        self.assertEqual(json.loads(stored_json(a)), a)
        self.assertEqual(object_sha256(a), object_sha256(b))
        with self.assertRaises(ValueError):
            stored_json({"invalid": float("nan")})

    def test_rejects_escaping_paths_and_unregistered_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("../outside.json", "/outside.json", "manifest.json",
                         ".activation.json", "a/../b.json"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    export_experiment(root, "example", "run", {name: ("result", {})},
                                      provenance={"revision": "fixture"})
            owner = "data/studies/example/experiments/run/"
            export_experiment(root, "example", "run", {"result.json": ("result", {})},
                              provenance={"revision": "fixture"})
            (root / (owner + "extra.json")).write_text("{}")
            with self.assertRaisesRegex(ValueError, "unregistered_artifact"):
                verify_experiment(root, owner + "manifest.json")

    def test_local_manifest_cannot_register_other_domain(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            owner = "data/studies/example/experiments/run/"
            export_experiment(root, "example", "run", {"result.json": ("result", {})},
                              provenance={"revision": "fixture"})
            path = root / (owner + "manifest.json")
            doc = json.loads(path.read_bytes())
            doc["artifacts"][0]["path"] = "data/studies/example/experiments/other/result.json"
            path.write_bytes(stored_json(doc))
            with self.assertRaisesRegex(ValueError, "invalid_experiment_owner"):
                load_inventory(root)

    def test_finalize_existing_directory_without_rewriting_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            owner = root / "data/studies/example/experiments/run"
            owner.mkdir(parents=True)
            frozen = b'{"frozen": true}'
            result = stored_json({"outcome": "provisional"})
            (owner / "input.json").write_bytes(frozen)
            (owner / "result.json").write_bytes(result)
            catalog = root / "data/manifest.json"
            original = b'{"generated":[],"evidence_objects":[]}\n'
            catalog.write_bytes(original)
            reviewed = {"input.json": ("input", hashlib.sha256(frozen).hexdigest()),
                        "result.json": ("result", hashlib.sha256(result).hexdigest())}
            manifest = owner / "manifest.json"
            (owner / "extra.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "unregistered_artifact"):
                finalize_experiment(root, "example", "run", reviewed,
                                    provenance={"revision": "fixture"})
            self.assertFalse(manifest.exists())
            (owner / "extra.json").unlink()
            (owner / "input.json").write_bytes(frozen + b" ")
            with self.assertRaisesRegex(ValueError, "artifact_reviewed_digest_mismatch"):
                finalize_experiment(root, "example", "run", reviewed,
                                    provenance={"revision": "fixture"})
            self.assertFalse(manifest.exists())
            self.assertEqual((owner / "input.json").read_bytes(), frozen + b" ")
            (owner / "input.json").write_bytes(frozen)
            doc = finalize_experiment(root, "example", "run", reviewed,
                                      provenance={"revision": "fixture"})
            self.assertEqual(verify_experiment(root, manifest.relative_to(root).as_posix()), doc)
            self.assertEqual((owner / "input.json").read_bytes(), frozen)
            self.assertEqual((owner / "result.json").read_bytes(), result)
            self.assertEqual(catalog.read_bytes(), original)
            saved = manifest.read_bytes()
            with self.assertRaises(FileExistsError):
                finalize_experiment(root, "example", "run", reviewed,
                                    provenance={"revision": "fixture"})
            self.assertEqual(manifest.read_bytes(), saved)
