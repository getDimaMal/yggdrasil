"""Guard production dependency directions and import-time side effects."""

import ast
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


def production_modules():
    return {
        "auditor."
        + ".".join(p.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__"): p
        for p in ROOT.rglob("*.py")
        if "tests" not in p.relative_to(ROOT).parts and p != ROOT / "__init__.py"
    }


class TestArchitecture(unittest.TestCase):
    def test_production_import_graph(self):
        modules = production_modules()
        graph = {}
        allowed = {
            "auditor_utils": set(),
            "models": {"models"},
            "experiment": {"models", "experiment"},
            "auditor_composition": {
                "experiment",
                "journal",
                "models",
                "execution",
                "owner_service",
            },
            "journal": {"journal", "models"},
            "owner_service": {"models", "experiment", "journal"},
            "protocols": {"models", "protocols"},
            "execution": {"models", "execution"},
            "controllers": {
                "models",
                "experiment",
                "protocols",
                "execution",
                "controllers",
                "journal",
                "auditor_composition",
            },
        }
        # Include the public package boundary in the test-import prohibition,
        # without treating its intentional service export as a subsystem edge.
        boundary = ROOT / "__init__.py"
        for node in ast.walk(ast.parse(boundary.read_text(), filename=str(boundary))):
            if isinstance(node, ast.ImportFrom):
                self.assertNotIn("tests", (node.module or "").split("."))
                self.assertTrue(all("tests" not in a.name.split(".") for a in node.names))
            elif isinstance(node, ast.Import):
                self.assertTrue(all("tests" not in a.name.split(".") for a in node.names))
        for name, path in modules.items():
            deps = self._module_dependencies(name, path, modules)
            owner = name.split(".")[1]
            for dep in deps:
                self.assertIn(dep.split(".")[1], allowed[owner] | {"auditor_utils"}, (name, dep))
            graph[name] = deps
        visiting, visited = set(), set()

        def visit(name):
            self.assertNotIn(name, visiting, "Dependency cycle at " + name)
            if name in visited:
                return
            visiting.add(name)
            for dep in graph.get(name, ()):
                visit(dep)
            visiting.remove(name)
            visited.add(name)

        for name in graph:
            visit(name)

    def _module_dependencies(self, name, path, modules):
        from auditor.execution import __all__ as execution_api
        from auditor.experiment import __all__ as experiment_api
        from auditor.journal import __all__ as journal_api

        apis = {
            "auditor.execution": execution_api,
            "auditor.experiment": experiment_api,
            "auditor.journal": journal_api,
        }
        legacy = {
            "auditor.adapters.github",
            "auditor.adapters.transport",
            "auditor.services.execution",
            "auditor.services.publication",
            "auditor.services.runner",
            "auditor.storage.ledger",
            "auditor.execution.runner_service",
            "auditor.execution.publication_service",
            "auditor.execution.transport_adapter",
            "auditor.models.journal",
            "auditor.models.approval",
            "auditor.services.planning",
            "auditor.services.authorization",
            "auditor.services.owner",
            "auditor.storage.journal",
            "auditor.journal_state",
            "auditor.journal.git_journal",
            "auditor.experiment.experiment_planning",
            "auditor.experiment.experiment_authorization",
            "auditor.experiment.approval_model",
            "auditor.experiment_composition",
            "auditor.controllers.composition",
        }
        package_exports = {
            "compose_context": "auditor_composition",
            "compose_experiment": "auditor_composition",
        }
        owner = name.split(".")[1]
        deps = set()
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            if isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    self.assertIn(owner, {"execution", "experiment", "journal"})
                    self.assertEqual(node.level, 1)
                    self.assertTrue(node.module)
                    base = "auditor." + owner + "." + base
                    self.assertIn(base, modules)
                    self.assertNotEqual(base, name)
                if base == "auditor" or base.startswith("auditor."):
                    self.assertNotIn("tests", base.split("."), (name, base))
                    self.assertNotIn(base, legacy, (name, base))
                    for alias in node.names:
                        self.assertNotIn("tests", alias.name.split("."), (name, base, alias.name))
                        self.assertNotIn(base + "." + alias.name, legacy, (name, base))
                    if base in apis:
                        self.assertNotEqual(name.split(".")[1], base.split(".")[1], (name, base))
                        self.assertTrue(all(alias.name in apis[base] for alias in node.names))
                    elif any(base.startswith(api + ".") for api in apis):
                        self.assertTrue(node.level, (name, base))
                    if base != "auditor":
                        deps.update(
                            base + "." + alias.name if base + "." + alias.name in modules else base
                            for alias in node.names
                        )
                    else:
                        targets = {
                            "auditor." + package_exports.get(alias.name, alias.name)
                            for alias in node.names
                        }
                        deps.update(targets & modules.keys())
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if not alias.name.startswith("auditor."):
                        continue

                    self.assertNotIn("tests", alias.name.split("."), (name, alias.name))
                    self.assertNotIn(alias.name, legacy, (name, alias.name))
                    private_api = any(alias.name.startswith(api + ".") for api in apis)
                    self.assertFalse(private_api, (name, alias.name))
                    if name.startswith("auditor.protocols."):
                        self.assertFalse(
                            alias.name.startswith(("auditor.manifests", "auditor.experiment")),
                            (name, alias.name),
                        )
                    deps.add(alias.name)

        return deps

    def test_scientific_method_has_no_io_or_experiment_selection(self):
        for name, path in production_modules().items():
            parsed = ast.parse(path.read_text())
            if name.startswith("auditor.protocols."):
                for node in ast.walk(parsed):
                    if isinstance(node, ast.ImportFrom):
                        self.assertTrue(
                            node.module in {"itertools", "auditor.auditor_utils"}
                            or node.module.startswith("auditor.models."),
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
            if name.startswith(("auditor.execution.", "auditor.experiment.")):
                for node in ast.walk(parsed):
                    if isinstance(node, ast.ImportFrom):
                        self.assertNotIn("load_wa_va_profile", {a.name for a in node.names})
        adapter = ROOT / "experiment" / "learning_commons_adapter.py"
        self.assertNotIn("from common import RELEASE", adapter.read_text())
        self.assertNotIn("from common import URL", adapter.read_text())

    def test_provider_wire_and_trial_reconstruction_boundaries(self):
        wire = (ROOT / "models" / "wire.py").read_text()
        self.assertNotIn(".provider.id", wire)
        for legacy_directory in ("adapters", "services", "storage"):
            self.assertFalse((ROOT / legacy_directory).exists())
        experiment = (ROOT / "experiment" / "experiment_service.py").read_text()
        self.assertNotIn("def reconstruct_historical", experiment)
        self.assertNotIn("def historical_validators", experiment)
        self.assertNotIn("def pilot_validators", experiment)
        for path in production_modules().values():
            source = path.read_text()
            self.assertNotIn("HistoricalEvidence", source, path)
            self.assertNotIn(".historical", source, path)
            self.assertNotIn("decode_historical_", source, path)
            self.assertNotIn("pilot_store", source, path)
            self.assertNotIn("task_outside_pilot", source, path)

    def test_no_deployment_pins_in_domain(self):
        import json
        import re

        from auditor.protocols import academic_alignment

        # Only the reviewed scientific method document may live in the domain.
        # Experiment profiles, infrastructure and activation JSON remain external.
        document = ROOT / "protocols" / "academic_alignment.json"
        self.assertEqual(
            set(ROOT.rglob("*.json")),
            {document},
            "Only scientific protocol JSON is allowed in auditor",
        )
        academic_alignment.validate_protocol(json.loads(document.read_bytes()))
        for path in production_modules().values():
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
            [sys.executable, "-B", "-c", code, *sorted(production_modules()), "features.inventory"],
            env={**os.environ, "PYTHONPATH": str(ROOT.parent)},
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_workflow_names_are_ticket_independent(self):
        root = ROOT.parents[2]
        for path in (root / ".github/workflows").glob("*.yml"):
            self.assertNotRegex(path.stem, r"(?i)\bygg[-_]?\d+\b")

    def test_unit_test_filenames_mirror_production_modules(self):
        exceptions = {"test_architecture.py", "test_integration.py", "test_reproducibility.py"}
        for path in ROOT.rglob("test_*.py"):
            parts = path.relative_to(ROOT).parts
            self.assertEqual(parts[-2], "tests", path)
            if len(parts) == 2 and path.name in exceptions:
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
        for path in production_modules().values():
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
