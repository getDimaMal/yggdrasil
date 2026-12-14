"""Verify the independent data registry boundaries and compatibility exports."""

import ast
import sys
from pathlib import Path

import data_paths
import experiment_storage
from auditor import auditor_utils
from auditor.models import integrity as legacy_integrity
from features import data_registry

SRC = Path(__file__).resolve().parents[1] / "src"
REGISTRY = SRC / "features" / "data_registry"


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
    allowed = {"features.data_registry": data_registry.__all__}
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


def test_legacy_imports_reference_the_same_implementations():
    renamed = {
        "experiment_manifests": "discover_experiment_manifests",
        "finalize_experiment": "finalize_experiment_inventory",
        "load_inventory": "load_data_inventory",
        "path_index": "build_path_index",
        "stored_json": "encode_stored_json",
        "verify_experiment": "verify_experiment_inventory",
    }

    for module, public in (
        (legacy_integrity, auditor_utils),
        (data_paths, data_registry),
        (experiment_storage, data_registry),
    ):
        for name in module.__all__:
            assert getattr(module, name) is getattr(public, renamed.get(name, name)), (module, name)
