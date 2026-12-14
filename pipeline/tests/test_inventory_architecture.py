"""Verify independent inventory ownership and public API boundaries."""

import ast
import sys
from pathlib import Path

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
