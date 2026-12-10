"""Guard production dependency directions and import-time side effects."""
import ast
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).parents[1]


def production_modules():
    return {"auditor." + ".".join(p.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__"): p
            for p in ROOT.rglob("*.py")
            if "tests" not in p.relative_to(ROOT).parts and p != ROOT / "__init__.py"}


class ArchitectureTests(unittest.TestCase):
    def test_production_import_graph(self):
        modules = production_modules()
        graph = {}
        allowed = {
            "models": {"models"},
            "config": {"models", "config"},
            "adapters": {"models", "config", "adapters"},
            "protocols": {"models", "config", "protocols"},
            "storages": {"models", "storages"},
            "services": {"models", "config", "adapters", "protocols", "storages", "services"},
            "controllers": {"adapters", "services", "controllers"},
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
            deps = set()
            for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
                if isinstance(node, ast.ImportFrom):
                    self.assertEqual(node.level, 0, "Use explicit absolute subsystem dependencies")
                    base = node.module or ""
                    if base == "auditor" or base.startswith("auditor."):
                        self.assertNotIn("tests", base.split("."), (name, base))
                        for alias in node.names:
                            self.assertNotIn("tests", alias.name.split("."), (name, base, alias.name))
                    if name.startswith("auditor.protocols.") and base.startswith("auditor.config"):
                        self.assertEqual(base, "auditor.config.loaders")
                        self.assertEqual({a.name for a in node.names}, {"_read_config"})
                    if base.startswith("auditor."):
                        deps.update(base + "." + alias.name if base + "." + alias.name in modules
                                    else base for alias in node.names)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith("auditor."):
                            self.assertNotIn("tests", alias.name.split("."), (name, alias.name))
                            if name.startswith("auditor.protocols."):
                                self.assertFalse(alias.name.startswith("auditor.config"), (name, alias.name))
                    deps.update(a.name for a in node.names if a.name.startswith("auditor."))
            owner = name.split(".")[1]
            for dep in deps:
                self.assertIn(dep.split(".")[1], allowed[owner], (name, dep))
                if owner == "protocols" and dep.startswith("auditor.config."):
                    self.assertEqual(dep, "auditor.config.loaders")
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
        proc = subprocess.run([sys.executable, "-B", "-c", code, *sorted(production_modules())],
            env={**os.environ, "PYTHONPATH": str(ROOT.parent)},
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
