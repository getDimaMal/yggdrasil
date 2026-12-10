"""Include the colocated auditor suite in the existing pipeline CI."""
from pathlib import Path
import unittest

SRC = Path(__file__).resolve().parents[1] / "src"


def load_tests(loader, tests, pattern):
    # A separate loader keeps discovery of the outer pipeline suite isolated.
    suite = unittest.TestLoader().discover(
        str(SRC / "auditor" / "tests"),
        pattern=pattern or "test_*.py",
        top_level_dir=str(SRC),
    )
    if suite.countTestCases() == 0:
        raise RuntimeError("Auditor test discovery returned no tests")
    tests.addTests(suite)
    return tests
