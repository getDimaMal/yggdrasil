"""Load central and co-located auditor tests through qualified module names."""
from fnmatch import fnmatchcase
from pathlib import Path
import unittest

SRC = Path(__file__).resolve().parents[1] / "src"
ROOT = SRC / "auditor"


def _test_ids(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _test_ids(item)
        else:
            yield item.id()


def load_tests(loader, tests, pattern):
    # Python 3.12 discovery does not descend into implicit namespace packages.
    # Qualified names avoid basename collisions and require no sys.path edits.
    modules = sorted(
        ".".join(path.relative_to(SRC).with_suffix("").parts)
        for path in ROOT.rglob("test_*.py")
        if "tests" in path.relative_to(ROOT).parts
        and fnmatchcase(path.name, pattern or "test_*.py")
    )
    if not modules or len(modules) != len(set(modules)):
        raise RuntimeError("Missing or duplicate auditor test modules")
    local_loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for module in modules:
        loaded = local_loader.loadTestsFromName(module)
        if local_loader.errors:
            raise RuntimeError("\n".join(local_loader.errors))
        if not loaded.countTestCases():
            raise RuntimeError("No auditor tests in " + module)
        suite.addTests(loaded)
    ids = list(_test_ids(suite))
    if len(ids) != len(set(ids)):
        raise RuntimeError("Duplicate auditor test IDs")
    tests.addTests(suite)
    return tests
