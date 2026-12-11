"""Check that the current release contains exactly its declared data."""
import json
import unittest
from validate_manifest import ROOT, MANIFEST

class DataInventoryTests(unittest.TestCase):
    def test_public_data_inventory(self):
        m=json.loads((ROOT/MANIFEST).read_bytes())
        expected={MANIFEST}|{r["path"] for r in m["generated"]+m["evidence_objects"]}
        entries=list((ROOT/"data").rglob("*"))
        self.assertFalse(any(p.is_symlink() for p in entries))
        actual={p.relative_to(ROOT).as_posix() for p in entries if p.is_file()}
        self.assertEqual(actual,expected)
        self.assertTrue(all((ROOT/path).stat().st_size<=20*1024*1024 for path in actual))


if __name__=="__main__":
    unittest.main()
