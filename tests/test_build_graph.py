import csv
import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.build_graph import COLUMNS, InvalidMap, build_graph

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/build_graph.py"
FIXTURE = ROOT / "tests/fixtures/academic_map.csv"


class BuildGraphTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.input = Path(directory.name) / "input.csv"
        self.output = Path(directory.name) / "graph.json"

    def write_rows(self, *rows):
        with self.input.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=COLUMNS)
            writer.writeheader()
            for row in rows:
                writer.writerow({"name": "Test", "domain": "Test", "type": "topic", **row})

    def run_converter(self, input_path, *args):
        return subprocess.run(
            [sys.executable, SCRIPT, "--input", input_path, "--output", self.output, *args],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_valid_fixture_including_utf8_and_csv_escaping(self):
        graph = build_graph(FIXTURE, is_mock=True)
        self.assertEqual(graph["metadata"]["schemaVersion"], 1)
        self.assertIs(graph["metadata"]["isMock"], True)
        self.assertEqual(len(graph["nodes"]), 4)
        node = graph["nodes"][1]
        self.assertEqual(node["name"], "Векторы, базис")
        self.assertEqual(node["description"], 'Термин "базис", пример:\nвторая строка.')
        self.assertEqual(node["externalCodes"], ["DEMO-1", "DEMO-2"])
        self.assertEqual(node["attributes"]["notes"], "Дополнительное поле")
        self.assertEqual(
            graph["edges"],
            [
                {
                    "id": "contains:MOCK-001:MOCK-002",
                    "source": "MOCK-001",
                    "target": "MOCK-002",
                    "type": "contains",
                },
                {
                    "id": "contains:MOCK-003:MOCK-004",
                    "source": "MOCK-003",
                    "target": "MOCK-004",
                    "type": "contains",
                },
                {
                    "id": "prerequisite:MOCK-002:MOCK-004",
                    "source": "MOCK-002",
                    "target": "MOCK-004",
                    "type": "prerequisite",
                },
            ],
        )

    def test_deterministic_utf8_output(self):
        first = self.run_converter(FIXTURE)
        self.assertEqual(first.returncode, 0, first.stderr)
        expected = self.output.read_bytes()
        second = self.run_converter(FIXTURE)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(expected, self.output.read_bytes())
        self.assertIn("Физика".encode(), expected)
        self.assertIs(json.loads(expected)["metadata"]["isMock"], True)

    def test_committed_demo_graph_matches_mock_csv(self):
        result = self.run_converter(Path("map/mock_academic_map.csv"), "--mode", "mock")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(
            self.output.read_bytes() == (ROOT / "knowledge/graph.json").read_bytes(),
            "Regenerate knowledge/graph.json from map/mock_academic_map.csv in mock mode.",
        )

    def test_duplicate_id(self):
        self.write_rows({"id": "MOCK-001"}, {"id": "MOCK-001"})
        with self.assertRaisesRegex(InvalidMap, r"line 3 .*duplicate ID.*line 2"):
            build_graph(self.input, is_mock=True)

    def test_missing_required_value(self):
        self.write_rows({"id": "MOCK-001", "name": ""})
        with self.assertRaisesRegex(InvalidMap, "line 2 .*name is required"):
            build_graph(self.input, is_mock=True)

    def test_invalid_links(self):
        cases = [
            ("parent_id", "MOCK-002", "missing contains source"),
            ("prerequisite_ids", "MOCK-002", "missing prerequisite source"),
            ("parent_id", "MOCK-001", "contains self-reference"),
            ("prerequisite_ids", "MOCK-001", "prerequisite self-reference"),
        ]
        for column, value, error in cases:
            with self.subTest(column=column, value=value):
                self.write_rows({"id": "MOCK-001", column: value})
                with self.assertRaisesRegex(InvalidMap, f"line 2 .*{error}"):
                    build_graph(self.input, is_mock=True)

    def test_duplicate_relation(self):
        self.write_rows(
            {"id": "MOCK-001"}, {"id": "MOCK-002", "prerequisite_ids": "MOCK-001; MOCK-001"}
        )
        with self.assertRaisesRegex(InvalidMap, "line 3 .*duplicate prerequisite relation"):
            build_graph(self.input, is_mock=True)

    def test_cycles_in_both_relation_types(self):
        for column, edge_type in (("parent_id", "contains"), ("prerequisite_ids", "prerequisite")):
            with self.subTest(column=column):
                self.write_rows(
                    {"id": "MOCK-001", column: "MOCK-002"}, {"id": "MOCK-002", column: "MOCK-001"}
                )
                with self.assertRaisesRegex(InvalidMap, f"line [23]: {edge_type} cycle: MOCK-00"):
                    build_graph(self.input, is_mock=True)

    def test_failed_conversion_leaves_previous_json(self):
        first = self.run_converter(FIXTURE)
        self.assertEqual(first.returncode, 0, first.stderr)
        previous = self.output.read_bytes()
        self.write_rows({"id": "MOCK-001", "parent_id": "MOCK-002"})
        failed = self.run_converter(self.input)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("line 2 ('MOCK-001')", failed.stderr)
        self.assertEqual(previous, self.output.read_bytes())

    def test_audit_mode_is_explicit(self):
        self.write_rows({"id": "audit:001"})
        mock = self.run_converter(self.input)
        self.assertNotEqual(mock.returncode, 0)
        self.assertFalse(self.output.exists())
        audit = self.run_converter(self.input, "--mode", "audit")
        self.assertEqual(audit.returncode, 0, audit.stderr)
        self.assertIs(json.loads(self.output.read_bytes())["metadata"]["isMock"], False)


if __name__ == "__main__":
    unittest.main()
