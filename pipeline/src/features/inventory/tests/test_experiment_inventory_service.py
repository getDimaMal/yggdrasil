import hashlib
import tempfile
from pathlib import Path

import pytest

from features.inventory import DataInventoryService, ExperimentInventoryService, encode_stored_json


@pytest.mark.parametrize(
    ("name", "role", "error"),
    [
        ("../outside.json", "result", "invalid_artifact_path"),
        ("/outside.json", "result", "invalid_artifact_path"),
        ("manifest.json", "result", "invalid_artifact_path"),
        (".activation.json", "result", "invalid_artifact_path"),
        ("a/../b.json", "result", "invalid_artifact_path"),
        ("result.json", "invalid role", "invalid_artifact_role"),
    ],
)
def test_rejects_escaping_paths_and_invalid_roles(name, role, error):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        inventory = DataInventoryService(root)
        experiments = ExperimentInventoryService(inventory)
        owner = root / "data/studies/example/experiments/run"
        owner.mkdir(parents=True)
        data = b"{}"
        (owner / "result.json").write_bytes(data)
        pin = hashlib.sha256(data).hexdigest()
        with pytest.raises(ValueError, match=error):
            experiments.finalize_inventory(
                "example",
                "run",
                {name: (role, pin)},
                provenance={"revision": "fixture"},
            )
        assert not (owner / "manifest.json").exists()
        assert list(owner.iterdir()) == [owner / "result.json"]


def test_local_manifest_cannot_register_other_domain():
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
        with pytest.raises(ValueError, match="invalid_experiment_owner"):
            inventory.load_inventory()


def test_finalize_existing_directory_without_rewriting_inputs():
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
        with pytest.raises(ValueError, match="unregistered_artifact"):
            experiments.finalize_inventory(
                "example", "run", reviewed, provenance={"revision": "fixture"}
            )
        assert not manifest.exists()
        (owner / "extra.json").unlink()
        (owner / "input.json").write_bytes(frozen + b" ")
        with pytest.raises(ValueError, match="artifact_reviewed_digest_mismatch"):
            experiments.finalize_inventory(
                "example", "run", reviewed, provenance={"revision": "fixture"}
            )
        assert not manifest.exists()
        assert (owner / "input.json").read_bytes() == frozen + b" "
        (owner / "input.json").write_bytes(frozen)
        doc = experiments.finalize_inventory(
            "example", "run", reviewed, provenance={"revision": "fixture"}
        )
        assert experiments.verify_inventory(manifest.relative_to(root).as_posix()) == doc
        assert (owner / "input.json").read_bytes() == frozen
        assert result_path.read_bytes() == result
        assert inventory.resolve_path(result_path.relative_to(root).as_posix()) == result_path
        assert len(inventory.load_inventory()[1]) == 1
        assert catalog.read_bytes() == original
        saved = manifest.read_bytes()
        with pytest.raises(FileExistsError):
            experiments.finalize_inventory(
                "example", "run", reviewed, provenance={"revision": "fixture"}
            )
        assert manifest.read_bytes() == saved
        result_path.write_bytes(result + b" ")
        with pytest.raises(ValueError, match="artifact_blob_mismatch"):
            experiments.verify_inventory(manifest.relative_to(root).as_posix())
        result_path.write_bytes(result)
        (owner / "extra.json").write_bytes(b"{}")
        with pytest.raises(ValueError, match="unregistered_artifact"):
            experiments.verify_inventory(manifest.relative_to(root).as_posix())
