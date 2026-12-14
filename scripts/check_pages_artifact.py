"""Verify that the GitHub Pages artifact contains the compiled app and demo data."""

import json
from pathlib import Path


def verify_pages_artifact(dist: Path, demo_graph: Path) -> None:
    expected_graph = demo_graph.read_bytes()
    metadata = json.loads(expected_graph)["metadata"]
    if metadata["isMock"] is not True or metadata["source"] != "map/mock_academic_map.csv":
        raise ValueError("Pages requires the demo graph generated from map/mock_academic_map.csv")

    if dist.is_symlink() or not (dist / "index.html").is_file():
        raise ValueError("Pages artifact must contain web/dist/index.html")

    graphs = []
    scripts = []
    for path in sorted(dist.rglob("*")):
        relative = path.relative_to(dist)
        if path.is_symlink():
            raise ValueError(f"Unexpected symbolic link in Pages artifact: {relative}")
        if relative in (Path("index.html"), Path("assets")):
            continue
        if relative.parent != Path("assets") or not path.is_file():
            raise ValueError(f"Unexpected path in Pages artifact: {relative}")
        if path.match("graph-*.json"):
            graphs.append(path)
        elif path.suffix == ".js":
            scripts.append(path)
        elif path.suffix not in {".css", ".woff", ".woff2"}:
            raise ValueError(f"Unexpected file in Pages artifact: {relative}")

    if not scripts:
        raise ValueError("Pages artifact must contain compiled JavaScript")
    if len(graphs) != 1 or graphs[0].read_bytes() != expected_graph:
        raise ValueError(
            "Pages artifact must contain exactly one graph JSON matching knowledge/graph.json"
        )


if __name__ == "__main__":
    try:
        verify_pages_artifact(Path("web/dist"), Path("knowledge/graph.json"))
    except (KeyError, OSError, TypeError, ValueError) as error:
        raise SystemExit(f"Invalid Pages artifact: {error}")
    print("Verified Pages artifact: compiled app and demo graph")
