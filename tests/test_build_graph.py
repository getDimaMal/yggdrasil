import csv
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from scripts.build_graph import COLUMNS, InvalidMap, build_graph

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/build_graph.py"
FIXTURE = ROOT / "tests/fixtures/academic_map.csv"


@pytest.fixture
def graph_paths():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        paths = (root / "input.csv", root / "graph.json")
        yield paths


def write_rows(input_path, *rows):
    with input_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({"name": "Test", "domain": "Test", "type": "topic", **row})


def run_converter(input_path, output_path, *args):
    return subprocess.run(
        [sys.executable, SCRIPT, "--input", input_path, "--output", output_path, *args],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_valid_fixture_including_utf8_and_csv_escaping():
    graph = build_graph(FIXTURE, is_mock=True)
    assert graph["metadata"]["schemaVersion"] == 1
    assert graph["metadata"]["isMock"] is True
    assert len(graph["nodes"]) == 4
    node = graph["nodes"][1]
    assert node["name"] == "Векторы, базис"
    assert node["description"] == 'Термин "базис", пример:\nвторая строка.'
    assert node["externalCodes"] == ["DEMO-1", "DEMO-2"]
    assert node["attributes"]["notes"] == "Дополнительное поле"
    assert graph["edges"] == [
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
    ]


def test_deterministic_utf8_output(graph_paths):
    _, output = graph_paths
    first = run_converter(FIXTURE, output)
    assert first.returncode == 0, first.stderr
    expected = output.read_bytes()
    second = run_converter(FIXTURE, output)
    assert second.returncode == 0, second.stderr
    assert expected == output.read_bytes()
    assert "Физика".encode() in expected
    assert json.loads(expected)["metadata"]["isMock"] is True


def test_committed_demo_graph_matches_mock_csv(graph_paths):
    _, output = graph_paths
    result = run_converter(Path("map/mock_academic_map.csv"), output, "--mode", "mock")
    assert result.returncode == 0, result.stderr
    expected = (ROOT / "knowledge/graph.json").read_bytes()
    message = "Regenerate knowledge/graph.json from map/mock_academic_map.csv in mock mode."
    assert output.read_bytes() == expected, message


def test_duplicate_id(graph_paths):
    input_path, _ = graph_paths
    write_rows(input_path, {"id": "MOCK-001"}, {"id": "MOCK-001"})
    with pytest.raises(InvalidMap, match=r"line 3 .*duplicate ID.*line 2"):
        build_graph(input_path, is_mock=True)


def test_missing_required_value(graph_paths):
    input_path, _ = graph_paths
    write_rows(input_path, {"id": "MOCK-001", "name": ""})
    with pytest.raises(InvalidMap, match="line 2 .*name is required"):
        build_graph(input_path, is_mock=True)


@pytest.mark.parametrize(
    ("column", "value", "error"),
    [
        ("parent_id", "MOCK-002", "missing contains source"),
        ("prerequisite_ids", "MOCK-002", "missing prerequisite source"),
        ("parent_id", "MOCK-001", "contains self-reference"),
        ("prerequisite_ids", "MOCK-001", "prerequisite self-reference"),
    ],
)
def test_invalid_links(graph_paths, column, value, error):
    input_path, _ = graph_paths
    write_rows(input_path, {"id": "MOCK-001", column: value})
    with pytest.raises(InvalidMap, match=f"line 2 .*{error}"):
        build_graph(input_path, is_mock=True)


def test_duplicate_relation(graph_paths):
    input_path, _ = graph_paths
    duplicate = {"id": "MOCK-002", "prerequisite_ids": "MOCK-001; MOCK-001"}
    write_rows(input_path, {"id": "MOCK-001"}, duplicate)
    with pytest.raises(InvalidMap, match="line 3 .*duplicate prerequisite relation"):
        build_graph(input_path, is_mock=True)


@pytest.mark.parametrize(
    ("column", "edge_type"), [("parent_id", "contains"), ("prerequisite_ids", "prerequisite")]
)
def test_cycles_in_both_relation_types(graph_paths, column, edge_type):
    input_path, _ = graph_paths
    first = {"id": "MOCK-001", column: "MOCK-002"}
    second = {"id": "MOCK-002", column: "MOCK-001"}
    write_rows(input_path, first, second)
    with pytest.raises(InvalidMap, match=f"line [23]: {edge_type} cycle: MOCK-00"):
        build_graph(input_path, is_mock=True)


def test_failed_conversion_leaves_previous_json(graph_paths):
    input_path, output = graph_paths
    first = run_converter(FIXTURE, output)
    assert first.returncode == 0, first.stderr
    previous = output.read_bytes()
    write_rows(input_path, {"id": "MOCK-001", "parent_id": "MOCK-002"})
    failed = run_converter(input_path, output)
    assert failed.returncode != 0
    assert "line 2 ('MOCK-001')" in failed.stderr
    assert previous == output.read_bytes()


def test_audit_mode_is_explicit(graph_paths):
    input_path, output = graph_paths
    write_rows(input_path, {"id": "audit:001"})
    mock = run_converter(input_path, output)
    assert mock.returncode != 0
    assert not output.exists()
    audit = run_converter(input_path, output, "--mode", "audit")
    assert audit.returncode == 0, audit.stderr
    assert json.loads(output.read_bytes())["metadata"]["isMock"] is False
