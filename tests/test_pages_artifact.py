import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from scripts.check_pages_artifact import verify_pages_artifact


def write_graph(demo_graph, bundled_graph, is_mock):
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
    demo_graph.write_bytes(data)
    bundled_graph.write_bytes(data)


@pytest.fixture
def pages_artifact():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        dist = root / "dist"
        assets = dist / "assets"
        assets.mkdir(parents=True)
        demo_graph = root / "graph.json"
        bundled_graph = assets / "graph-demo.json"
        write_graph(demo_graph, bundled_graph, is_mock=True)
        (dist / "index.html").write_text("<!doctype html>", encoding="utf-8")
        (assets / "index-demo.js").write_text("export {};", encoding="utf-8")
        paths = (dist, assets, demo_graph, bundled_graph)
        yield paths


def test_accepts_compiled_app_and_demo_graph(pages_artifact):
    dist, _, demo_graph, _ = pages_artifact
    verify_pages_artifact(dist, demo_graph)


def test_rejects_non_mock_graph(pages_artifact):
    dist, _, demo_graph, bundled_graph = pages_artifact
    write_graph(demo_graph, bundled_graph, is_mock=False)
    with pytest.raises(ValueError, match="requires the demo graph"):
        verify_pages_artifact(dist, demo_graph)


def test_rejects_an_extra_or_different_graph(pages_artifact):
    dist, assets, demo_graph, bundled_graph = pages_artifact
    other_graph = assets / "graph-other.json"
    other_graph.write_bytes(demo_graph.read_bytes())
    with pytest.raises(ValueError, match="exactly one graph JSON"):
        verify_pages_artifact(dist, demo_graph)

    other_graph.unlink()
    bundled_graph.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="matching knowledge/graph.json"):
        verify_pages_artifact(dist, demo_graph)


@pytest.mark.parametrize("name", ["audit.csv", "index-demo.js.map", "audit.json"])
def test_rejects_csv_source_maps_and_other_json(pages_artifact, name):
    dist, assets, demo_graph, _ = pages_artifact
    unexpected = assets / name
    unexpected.touch()
    with pytest.raises(ValueError, match="Unexpected file"):
        verify_pages_artifact(dist, demo_graph)
    unexpected.unlink()
