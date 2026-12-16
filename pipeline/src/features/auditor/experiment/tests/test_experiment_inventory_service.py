import hashlib
import tempfile
from pathlib import Path

import pytest
from core.files import FileService
from features.auditor.experiment import ExperimentInventoryService


@pytest.mark.parametrize(
    "alias", ["data/current.json", "data/../secret", "/outside", "data\\old.json"]
)
def test_index_rejects_ambiguous_and_unsafe_aliases(alias):
    with pytest.raises(ValueError):
        ExperimentInventoryService.build_path_index(
            [{"path": "data/current.json", "previous_paths": [alias]}]
        )


def test_resolution_rejects_unknown_collision_and_symlink():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        inventory = ExperimentInventoryService(FileService(root))
        (root / "data").mkdir()
        current = root / "data/current.json"
        current.write_text("{}")
        index = {"data/old.json": "data/current.json", "data/current.json": "data/current.json"}
        assert inventory.resolve_path("data/old.json", index=index) == current
        with pytest.raises(ValueError, match="unknown_data_path"):
            inventory.resolve_path("data/missing.json", index=index)
        (root / "data/old.json").write_text("{}")
        with pytest.raises(ValueError, match="ambiguous_data_path"):
            inventory.resolve_path("data/old.json", index=index)
        current.unlink()
        current.symlink_to(root / "outside.json")
        with pytest.raises(ValueError, match="unsafe_data_path"):
            inventory.resolve_path("data/current.json", index=index)


def test_empty_inventory_rejects_unregistered_file(tmp_path):
    inventory = ExperimentInventoryService(FileService(tmp_path))
    (tmp_path / "data").mkdir()
    (tmp_path / "data/new.json").write_text("{}")
    with pytest.raises(ValueError, match="unknown_data_path"):
        inventory.resolve_path("data/new.json")


def test_local_manifest_rejects_duplicate_keys(tmp_path):
    inventory = ExperimentInventoryService(FileService(tmp_path))
    owner = tmp_path / "data/studies/example/experiments/run"
    owner.mkdir(parents=True)
    (owner / "manifest.json").write_text('{"schema":"experiment-inventory","schema":"duplicate"}')
    with pytest.raises(ValueError, match="duplicate_manifest_key"):
        inventory.load_inventory()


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
        inventory = ExperimentInventoryService(FileService(root))
        owner = root / "data/studies/example/experiments/run"
        owner.mkdir(parents=True)
        data = b"{}"
        (owner / "result.json").write_bytes(data)
        pin = hashlib.sha256(data).hexdigest()
        artifacts = {name: (role, pin)}
        with pytest.raises(ValueError, match=error):
            inventory.finalize_inventory(
                "example", "run", artifacts, provenance={"revision": "fixture"}
            )
        assert not (owner / "manifest.json").exists()
        assert list(owner.iterdir()) == [owner / "result.json"]


def test_local_manifest_cannot_register_other_domain():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        inventory = ExperimentInventoryService(FileService(root))
        owner = root / "data/studies/example/experiments/run"
        owner.mkdir(parents=True)
        raw = b"{}"
        (owner / "result.json").write_bytes(raw)
        artifacts = {"result.json": ("result", hashlib.sha256(raw).hexdigest())}
        doc = inventory.finalize_inventory(
            "example", "run", artifacts, provenance={"revision": "fixture"}
        )
        doc["artifacts"][0]["path"] = "data/studies/example/experiments/other/result.json"
        (owner / "manifest.json").write_bytes(FileService.encode_stored_json(doc))
        with pytest.raises(ValueError, match="invalid_experiment_owner"):
            inventory.load_inventory()


def test_finalize_existing_directory_without_rewriting_inputs():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        inventory = ExperimentInventoryService(FileService(root))
        owner = root / "data/studies/example/experiments/run"
        owner.mkdir(parents=True)
        frozen = b'{"frozen": true}'
        result = FileService.encode_stored_json({"outcome": "provisional", "label": "λ"})
        (owner / "input.json").write_bytes(frozen)
        evidence = owner / "evidence"
        evidence.mkdir()
        result_path = evidence / "result.json"
        result_path.write_bytes(result)
        reviewed = {
            "input.json": ("input", hashlib.sha256(frozen).hexdigest()),
            "evidence/result.json": ("result", hashlib.sha256(result).hexdigest()),
        }
        manifest = owner / "manifest.json"
        (owner / "extra.json").write_bytes(b"{}")
        with pytest.raises(ValueError, match="unregistered_artifact"):
            inventory.finalize_inventory(
                "example", "run", reviewed, provenance={"revision": "fixture"}
            )
        assert not manifest.exists()
        (owner / "extra.json").unlink()
        (owner / "input.json").write_bytes(frozen + b" ")
        with pytest.raises(ValueError, match="artifact_reviewed_digest_mismatch"):
            inventory.finalize_inventory(
                "example", "run", reviewed, provenance={"revision": "fixture"}
            )
        assert not manifest.exists()
        assert (owner / "input.json").read_bytes() == frozen + b" "
        (owner / "input.json").write_bytes(frozen)
        doc = inventory.finalize_inventory(
            "example", "run", reviewed, provenance={"revision": "fixture"}
        )
        assert inventory.verify_inventory(manifest.relative_to(root).as_posix()) == doc
        assert (owner / "input.json").read_bytes() == frozen
        assert result_path.read_bytes() == result
        assert inventory.resolve_path(result_path.relative_to(root).as_posix()) == result_path
        assert len(inventory.load_inventory()) == 1
        saved = manifest.read_bytes()
        with pytest.raises(FileExistsError):
            inventory.finalize_inventory(
                "example", "run", reviewed, provenance={"revision": "fixture"}
            )
        assert manifest.read_bytes() == saved
        result_path.write_bytes(result + b" ")
        with pytest.raises(ValueError, match="artifact_blob_mismatch"):
            inventory.verify_inventory(manifest.relative_to(root).as_posix())
        result_path.write_bytes(result)
        (owner / "extra.json").write_bytes(b"{}")
        with pytest.raises(ValueError, match="unregistered_artifact"):
            inventory.verify_inventory(manifest.relative_to(root).as_posix())
