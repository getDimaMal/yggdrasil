import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.check_pages_artifact import verify_pages_artifact


class PagesArtifactTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.dist = root / "dist"
        self.assets = self.dist / "assets"
        self.assets.mkdir(parents=True)
        self.demo_graph = root / "graph.json"
        self.bundled_graph = self.assets / "graph-demo.json"
        self.write_graph(is_mock=True)
        (self.dist / "index.html").write_text("<!doctype html>", encoding="utf-8")
        (self.assets / "index-demo.js").write_text("export {};", encoding="utf-8")

    def write_graph(self, is_mock):
        graph = {
            "metadata": {
                "schemaVersion": 1,
                "source": "map/mock_academic_map.csv",
                "isMock": is_mock,
            },
            "nodes": [],
            "edges": [],
        }
        data = json.dumps(graph).encode("utf-8")
        self.demo_graph.write_bytes(data)
        self.bundled_graph.write_bytes(data)

    def test_accepts_compiled_app_and_demo_graph(self):
        verify_pages_artifact(self.dist, self.demo_graph)

    def test_rejects_non_mock_graph(self):
        self.write_graph(is_mock=False)
        with self.assertRaisesRegex(ValueError, "requires the demo graph"):
            verify_pages_artifact(self.dist, self.demo_graph)

    def test_rejects_an_extra_or_different_graph(self):
        other_graph = self.assets / "graph-other.json"
        other_graph.write_bytes(self.demo_graph.read_bytes())
        with self.assertRaisesRegex(ValueError, "exactly one graph JSON"):
            verify_pages_artifact(self.dist, self.demo_graph)

        other_graph.unlink()
        self.bundled_graph.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "matching knowledge/graph.json"):
            verify_pages_artifact(self.dist, self.demo_graph)

    def test_rejects_csv_source_maps_and_other_json(self):
        for name in ("audit.csv", "index-demo.js.map", "audit.json"):
            with self.subTest(name=name):
                unexpected = self.assets / name
                unexpected.touch()
                with self.assertRaisesRegex(ValueError, "Unexpected file"):
                    verify_pages_artifact(self.dist, self.demo_graph)
                unexpected.unlink()
