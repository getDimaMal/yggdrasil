"""Verify the independent data registry boundaries and compatibility exports."""

import ast
import sys
from hashlib import sha256
from pathlib import Path

import data_paths
import experiment_storage
from auditor import auditor_utils
from auditor.models import integrity as legacy_integrity
from features import inventory

SRC = Path(__file__).resolve().parents[1] / "src"
REGISTRY = SRC / "features" / "inventory"


def production_files(root):
    return [path for path in root.rglob("*.py") if "tests" not in path.relative_to(root).parts]


def test_registry_depends_only_on_standard_library_and_its_own_owner():
    for path in production_files(REGISTRY):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name.split(".")[0] for alias in node.names]
                assert all(name in sys.stdlib_module_names for name in names), (path, names)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    assert node.level == 1 and node.module, (path, node.module)
                    assert (path.parent / (node.module + ".py")).is_file(), (path, node.module)
                    assert all(alias.name != "*" for alias in node.names), path
                else:
                    assert (node.module or "").split(".")[0] in sys.stdlib_module_names, (
                        path,
                        node.module,
                    )


def test_production_uses_public_registry_api():
    allowed = {"features.inventory": inventory.__all__}
    legacy = {"auditor.models.integrity", "data_paths", "experiment_storage"}
    # Existing direct consumers until Pipeline composition is separated.
    auditor_consumers = {
        "auditor/controllers/composition.py",
        "auditor/manifests.py",
        "auditor/storage/journal.py",
    }

    for path in production_files(SRC):
        if path.is_relative_to(REGISTRY):
            continue

        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and not node.level:
                base = node.module or ""
                assert base not in legacy, (path, base)

                if base == "features" or base.startswith("features."):
                    assert base in allowed, (path, base)
                    relative = path.relative_to(SRC)
                    assert (
                        relative.parts[0] != "auditor" or relative.as_posix() in auditor_consumers
                    ), path
                    assert all(alias.name in allowed[base] for alias in node.names), (path, base)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name not in legacy, (path, alias.name)
                    assert not (alias.name == "features" or alias.name.startswith("features.")), (
                        path,
                        alias.name,
                    )


def test_legacy_imports_preserve_pure_operations():
    for name in legacy_integrity.__all__:
        assert getattr(legacy_integrity, name) is getattr(auditor_utils, name)

    assert data_paths.path_index is inventory.DataInventoryService.build_path_index
    assert data_paths.read_manifest is inventory.DataInventoryService.read_manifest
    assert experiment_storage.stored_json is inventory.encode_stored_json
    assert experiment_storage.parse_json is inventory.parse_json
    assert experiment_storage.object_sha256 is inventory.object_sha256


def test_legacy_inventory_calls_delegate_to_services(tmp_path):
    data = inventory.DataInventoryService(tmp_path)
    assert data_paths.load_inventory(tmp_path) == data.load_inventory()
    assert list(data_paths.experiment_manifests(tmp_path)) == list(
        data.discover_experiment_manifests()
    )
    assert data_paths.resolve_data_path(tmp_path, "data/input.json") == data.resolve_path(
        "data/input.json"
    )


def test_legacy_experiment_finalization_delegates_to_services(tmp_path):
    owner = tmp_path / "data/studies/example/experiments/run"
    owner.mkdir(parents=True)
    raw = b"{}"
    (owner / "result.json").write_bytes(raw)
    doc = experiment_storage.finalize_experiment(
        tmp_path,
        "example",
        "run",
        {"result.json": ("result", sha256(raw).hexdigest())},
        provenance={"fixture": True},
    )
    path = (owner / "manifest.json").relative_to(tmp_path).as_posix()
    service = inventory.ExperimentInventoryService(inventory.DataInventoryService(tmp_path))
    assert experiment_storage.verify_experiment(tmp_path, path) == service.verify_inventory(path)
    assert inventory.DataInventoryService(tmp_path).read_experiment_manifest(path) == doc
    assert data_paths.read_experiment_manifest(tmp_path, path) == doc
