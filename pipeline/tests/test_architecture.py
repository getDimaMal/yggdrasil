"""Enforce Pipeline ownership, explicit APIs and import safety across functional features."""

import ast
import os
import subprocess
import sys
import unittest
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
ROOT = SRC / "features" / "auditor"
PREFIX = "features.auditor"
AUDITOR_OWNERS = {"execution", "experiment", "journal", "models", "protocols"}
SHARED_AUDITOR = {"auditor_utils", "models"}


def production_modules(root=SRC):
    return {
        ".".join(p.relative_to(root).with_suffix("").parts).removesuffix(".__init__"): p
        for p in root.rglob("*.py")
        if "tests" not in p.relative_to(root).parts
    }


def module_package(name, path):
    return name if path.name == "__init__.py" else name.rpartition(".")[0]


def public_exports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets
        ):
            return set(ast.literal_eval(node.value))
    return set()


def feature_owner(name):
    parts = name.split(".")
    return parts[1] if len(parts) >= 2 and parts[0] == "features" else None


def auditor_owner(name):
    parts = name.split(".")
    return parts[2] if len(parts) >= 3 and name.startswith(PREFIX + ".") else None


def check_edge(name, target, *, relative, alias, apis):
    source_feature, target_feature = feature_owner(name), feature_owner(target)
    assert "tests" not in target.split(".") and "tests" not in alias.split("."), (name, target)
    assert name != target, (name, target)
    assert not (target == "auditor" or target.startswith("auditor.")), (name, target)
    if source_feature:
        assert source_feature == target_feature, (name, target)
        assert relative, (name, target, "internal imports must be relative")
    elif target_feature:
        assert target in {PREFIX, "features.inventory"}, (name, target)
        assert alias in apis[target], (name, target, alias)
    if source_feature == "inventory":
        assert target.startswith("features.inventory."), (name, target)
        assert len(target.split(".")) == 3, (name, target)
    if source_feature == "auditor":
        source, dest = auditor_owner(name), auditor_owner(target)
        assert target != PREFIX, (name, target, "self package import")
        if source in AUDITOR_OWNERS:
            assert target != PREFIX + "." + source, (name, target, "self package import")
            assert dest in {source} | SHARED_AUDITOR, (name, target)
            if source == "models":
                assert dest in SHARED_AUDITOR, (name, target)
            if source == "protocols":
                assert dest in SHARED_AUDITOR | {"protocols"}, (name, target)
        if source == "auditor_utils":
            assert False, (name, target)
        if source == "auditor_service":
            assert dest in AUDITOR_OWNERS | {"auditor_utils"}, (name, target)
        if dest in {"execution", "experiment", "journal"} and dest != source:
            assert target == PREFIX + "." + dest, (name, target)
            module_binding = name == PREFIX + ".auditor_service" and alias == dest == "journal"
            assert alias in apis[target] or module_binding, (name, target, alias)


def resolve_from(node, name, path):
    if not node.level:
        return node.module or ""
    package = module_package(name, path).split(".")
    assert node.level <= len(package), (name, node.level)
    parent = package[: len(package) - node.level + 1]
    return ".".join(parent + ([node.module] if node.module else []))


def from_dependencies(node, name, path, modules, apis):
    base = resolve_from(node, name, path)
    deps = set()
    for alias in node.names:
        assert alias.name != "*", (name, base)
        candidate = base + "." + alias.name
        target = candidate if candidate in modules else base
        if target in modules:
            check_edge(name, target, relative=bool(node.level), alias=alias.name, apis=apis)
            deps.add(target)
        else:
            check_external(name, target, modules)
    return deps


def import_dependencies(node, name, modules, apis):
    deps = set()
    for alias in node.names:
        if alias.name in modules:
            assert not feature_owner(alias.name), (name, alias.name)
            check_edge(name, alias.name, relative=False, alias="", apis=apis)
            deps.add(alias.name)
        else:
            check_external(name, alias.name, modules)
    return deps


def dependency_graph(modules):
    apis = {name: public_exports(p) for name, p in modules.items() if p.name == "__init__.py"}
    graph = {}
    for name, path in modules.items():
        deps = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                deps.update(from_dependencies(node, name, path, modules, apis))
            elif isinstance(node, ast.Import):
                deps.update(import_dependencies(node, name, modules, apis))
        graph[name] = deps
    return graph


def check_external(name, target, modules):
    root = target.split(".")[0]
    assert "tests" not in target.split("."), (name, target)
    assert root in sys.stdlib_module_names, (name, target)
    assert root not in modules, (name, target)


def assert_acyclic(graph):
    visiting, visited = set(), set()

    def visit(name):
        assert name not in visiting, "Dependency cycle at " + name
        if name in visited:
            return
        visiting.add(name)
        for dep in graph.get(name, ()):
            visit(dep)
        visiting.remove(name)
        visited.add(name)

    for name in graph:
        visit(name)


def test_production_import_graph():
    assert_acyclic(dependency_graph(production_modules()))


@pytest.mark.parametrize(
    ("source", "target", "relative", "alias"),
    [
        ("features.auditor.experiment.impl", "features.inventory", False, "DataInventoryService"),
        ("features.inventory.storage", PREFIX, False, "compose_auditor"),
        (PREFIX + ".execution.impl", PREFIX + ".auditor_service", True, "compose_runner"),
        ("features.auditor.execution.impl", PREFIX + ".journal", True, "JournalStorage"),
        ("features.auditor.experiment.impl", PREFIX + ".experiment", True, "ExperimentService"),
        (
            "pipeline_composition",
            PREFIX + ".models.infrastructure_model",
            False,
            "ExecutionContext",
        ),
        ("pipeline_composition", PREFIX, False, "non_public"),
        ("features.auditor.experiment.impl", PREFIX + ".tests.fixtures", True, "EXPERIMENT"),
        ("features.auditor.experiment.impl", "pipeline_composition", False, "compose_auditor"),
    ],
)
def test_rejects_forbidden_dependencies(source, target, relative, alias):
    apis = {
        PREFIX: {"compose_auditor"},
        "features.inventory": {"DataInventoryService"},
        PREFIX + ".journal": {"JournalStorage"},
        PREFIX + ".experiment": {"ExperimentService"},
    }
    with pytest.raises(AssertionError):
        check_edge(source, target, relative=relative, alias=alias, apis=apis)


def test_rejects_cycle():
    with pytest.raises(AssertionError, match="Dependency cycle"):
        assert_acyclic({"a": {"b"}, "b": {"a"}})


def test_only_canonical_auditor_feature_exists():
    assert ROOT.is_dir()
    assert not (SRC / "auditor").exists()
    assert (ROOT / "auditor_service.py").is_file()
    assert not (ROOT / "owner_service.py").exists()
    assert not (ROOT / "auditor_composition.py").exists()


def auditor_modules():
    return {name: p for name, p in production_modules().items() if name.startswith(PREFIX + ".")}


def test_auditor_component_names_match_their_roles():
    for path in auditor_modules().values():
        stem = path.stem
        if path.parent.name == "models":
            assert stem.endswith(("_model", "_protocol")), path
        if stem.endswith(("_service", "_storage", "_adapter")):
            expected = "".join(
                "GitHub" if part == "github" else part.title() for part in stem.split("_")
            )
            classes = {
                node.name
                for node in ast.parse(path.read_text()).body
                if isinstance(node, ast.ClassDef)
            }
            assert expected in classes, (path, expected)


class TestDomainArchitecture(unittest.TestCase):
    def test_scientific_method_has_no_io_or_experiment_selection(self):
        for name, path in auditor_modules().items():
            parsed = ast.parse(path.read_text())
            if name.startswith("features.auditor.protocols."):
                for node in ast.walk(parsed):
                    if isinstance(node, ast.ImportFrom):
                        self.assertTrue(
                            node.module in {"itertools", "auditor_utils"}
                            or (node.level == 2 and node.module.startswith("models.")),
                            (name, node.module),
                        )
                    elif isinstance(node, ast.Import):
                        self.fail((name, "unexpected scientific module import", node.names))
                    elif isinstance(node, ast.Call):
                        self.assertNotIn(
                            getattr(node.func, "id", None), {"open", "Path", "eval", "exec"}
                        )
                        self.assertNotIn(
                            getattr(node.func, "attr", None),
                            {
                                "read_bytes",
                                "read_text",
                                "open",
                                "request",
                                "urlopen",
                                "connect",
                                "run",
                            },
                        )
            if name.startswith(("features.auditor.execution.", "features.auditor.experiment.")):
                for node in ast.walk(parsed):
                    if isinstance(node, ast.ImportFrom):
                        self.assertNotIn("load_wa_va_profile", {a.name for a in node.names})
        adapter = ROOT / "experiment" / "learning_commons_adapter.py"
        self.assertNotIn("from common import RELEASE", adapter.read_text())
        self.assertNotIn("from common import URL", adapter.read_text())

    def test_provider_wire_and_trial_reconstruction_boundaries(self):
        wire = (ROOT / "models" / "wire_protocol.py").read_text()
        self.assertNotIn(".provider.id", wire)
        for legacy_directory in ("adapters", "services", "storage"):
            self.assertFalse((ROOT / legacy_directory).exists())
        experiment = (ROOT / "experiment" / "experiment_service.py").read_text()
        self.assertNotIn("def reconstruct_historical", experiment)
        self.assertNotIn("def historical_validators", experiment)
        self.assertNotIn("def pilot_validators", experiment)
        for path in auditor_modules().values():
            source = path.read_text()
            self.assertNotIn("HistoricalEvidence", source, path)
            self.assertNotIn(".historical", source, path)
            self.assertNotIn("decode_historical_", source, path)
            self.assertNotIn("pilot_store", source, path)
            self.assertNotIn("task_outside_pilot", source, path)

    def test_no_deployment_pins_in_domain(self):
        import json
        import re

        from features.auditor import academic_alignment

        # Only the reviewed scientific method document may live in the domain.
        # Experiment profiles, infrastructure and activation JSON remain external.
        document = ROOT / "protocols" / "academic_alignment.json"
        self.assertEqual(
            set(ROOT.rglob("*.json")), {document}, "Only scientific protocol JSON belongs here"
        )
        academic_alignment.validate_protocol(json.loads(document.read_bytes()))
        for path in auditor_modules().values():
            text = path.read_text()
            self.assertIsNone(re.search(r'["\'][0-9a-f]{64}["\']', text), path)
            self.assertNotIn("getDimaMal/yggdrasil", text, path)
            self.assertNotRegex(text, r"(?i)\bygg[-_]?\d+\b", path)

    def test_fresh_imports_do_not_open_config_or_use_network(self):
        # Interpreter/module-loader reads are unavoidable; block application I/O.
        code = r"""
import builtins, importlib, os, pathlib, socket, subprocess, sys
import dataclasses, typing, sqlite3, hashlib, json, re, base64, math, tempfile
from unittest.mock import patch
from contextlib import ExitStack

def forbidden(*args, **kwargs):
    raise AssertionError("business I/O during import")

with ExitStack() as stack:
    for obj, name in ((pathlib.Path, "read_bytes"), (pathlib.Path, "read_text"),
                      (pathlib.Path, "open"), (pathlib.Path, "resolve"),
                      (builtins, "open"), (os, "open"), (subprocess, "run"),
                      (socket, "create_connection"), (socket, "socket")):
        stack.enter_context(patch.object(obj, name, side_effect=forbidden))
    for name in sys.argv[1:]:
        importlib.import_module(name)
"""
        proc = subprocess.run(
            [sys.executable, "-B", "-c", code, *sorted(production_modules())],
            env={**os.environ, "PYTHONPATH": str(SRC)},
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_workflow_names_are_ticket_independent(self):
        root = SRC.parents[1]
        for path in (root / ".github/workflows").glob("*.yml"):
            self.assertNotRegex(path.stem, r"(?i)\bygg[-_]?\d+\b")

    def test_unit_test_filenames_mirror_production_modules(self):
        exceptions = {"test_reproducibility.py", "test_inventory_integrity.py"}
        for path in (SRC / "features").rglob("test_*.py"):
            parts = path.relative_to(SRC / "features").parts
            self.assertEqual(parts[-2], "tests", path)
            if len(parts) == 3 and path.name in exceptions:
                continue
            self.assertTrue(
                path.parent.parent.joinpath(path.name.removeprefix("test_")).is_file(), path
            )
            tree = ast.parse(path.read_text())
            for node in tree.body:
                if isinstance(node, ast.ClassDef) and any(
                    isinstance(base, ast.Attribute) and base.attr == "TestCase"
                    for base in node.bases
                ):
                    self.assertTrue(node.name.startswith("Test"), (path, node.name))

    def test_active_alignment_has_no_regional_field_names(self):
        for path in auditor_modules().values():
            source = path.read_text().lower()
            for name in (
                "washington",
                "virginia",
                "wa_components",
                "va_components",
                "wa_broader",
                "wa_narrower",
                "wa-va-academic-alignment",
            ):
                self.assertNotIn(name, source, (path, name))
