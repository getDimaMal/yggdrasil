import pathlib
import subprocess
import sys
import unittest

class SyntheticSmokeFixtures(unittest.TestCase):
    def test_offline_fixtures(self):
        script = pathlib.Path(__file__).resolve().parents[1] / "tools" / "ygg046_smoke.py"
        completed = subprocess.run([sys.executable, str(script), "--self-test"],
                                   capture_output=True, text=True, timeout=15, check=True)
        self.assertIn("Offline fixture checks passed", completed.stdout)

if __name__ == "__main__":
    unittest.main()
