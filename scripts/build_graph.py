"""Validate an academic-map CSV and build the neutral graph JSON."""

import argparse
import csv
import json
import os
import sys
import tempfile
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from urllib.parse import quote


COLUMNS = (
    "id", "parent_id", "name", "level", "type", "domain",
    "prerequisite_ids", "external_codes", "description",
)
REQUIRED_VALUES = ("id", "name", "type", "domain")
LEVELS = {"", "Foundation", "Bachelor", "Master"}
TYPES = {"domain", "discipline", "topic"}


class InvalidMap(ValueError):
    pass


def read_rows(path, is_mock):
    rows = {}
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        try:
            header = [field.strip() for field in next(reader, [])]
            missing = [field for field in COLUMNS if field not in header]
            if missing:
                raise InvalidMap(f"line 1: missing columns: {', '.join(missing)}")
            if "" in header or len(set(header)) != len(header):
                raise InvalidMap("line 1: empty or duplicate column name")

            line = reader.line_num + 1
            for values in reader:
                if values:
                    if len(values) != len(header):
                        raise InvalidMap(f"line {line}: expected {len(header)} fields, got {len(values)}")
                    row = dict(zip(header, (value.strip() for value in values)))
                    node_id = row["id"]
                    location = f"line {line} ({node_id!r})"
                    for field in REQUIRED_VALUES:
                        if not row[field]:
                            raise InvalidMap(f"{location}: {field} is required")
                    if node_id in rows:
                        first_line, _ = rows[node_id]
                        raise InvalidMap(f"{location}: duplicate ID, first seen on line {first_line}")
                    if is_mock and not node_id.startswith("MOCK-"):
                        raise InvalidMap(f"{location}: mock IDs must start with MOCK-")
                    if ";" in node_id:
                        raise InvalidMap(f"{location}: ID cannot contain the list delimiter ';'")
                    if row["level"] not in LEVELS:
                        raise InvalidMap(f"{location}: unknown level {row['level']!r}")
                    if row["type"] not in TYPES:
                        raise InvalidMap(f"{location}: unknown type {row['type']!r}")
                    rows[node_id] = (line, row)
                line = reader.line_num + 1
        except (csv.Error, UnicodeError) as error:
            raise InvalidMap(f"near line {reader.line_num + 1}: {error}") from error

    if not rows:
        raise InvalidMap("line 2: expected at least one data row")
    return rows


def split_list(value):
    return [part.strip() for part in value.split(";") if part.strip()]


def build_graph(path, is_mock):
    rows = read_rows(path, is_mock)
    nodes = []
    edges = []
    edge_ids = set()
    relations = {"contains": TopologicalSorter(), "prerequisite": TopologicalSorter()}

    for node_id, (line, row) in rows.items():
        node = {
            "id": node_id,
            "name": row["name"],
            "level": row["level"],
            "type": row["type"],
            "domain": row["domain"],
            "description": row["description"],
            "externalCodes": split_list(row["external_codes"]),
        }
        attributes = {key: value for key, value in row.items() if key not in COLUMNS}
        if attributes:
            node["attributes"] = attributes
        nodes.append(node)

        parent = row["parent_id"]
        sources = {
            "contains": [parent] if parent else [],
            "prerequisite": split_list(row["prerequisite_ids"]),
        }
        for edge_type, source_ids in sources.items():
            for source_id in source_ids:
                location = f"line {line} ({node_id!r})"
                if source_id not in rows:
                    raise InvalidMap(f"{location}: missing {edge_type} source {source_id!r}")
                if source_id == node_id:
                    raise InvalidMap(f"{location}: {edge_type} self-reference")
                edge_id = f"{edge_type}:{quote(source_id, safe='')}:{quote(node_id, safe='')}"
                if edge_id in edge_ids:
                    raise InvalidMap(f"{location}: duplicate {edge_type} relation from {source_id!r}")
                edge_ids.add(edge_id)
                edges.append({
                    "id": edge_id,
                    "source": source_id,
                    "target": node_id,
                    "type": edge_type,
                })
                relations[edge_type].add(node_id, source_id)

    for edge_type, graph in relations.items():
        try:
            graph.prepare()
        except CycleError as error:
            cycle = error.args[1]
            names = " -> ".join(cycle)
            raise InvalidMap(f"line {rows[cycle[0]][0]}: {edge_type} cycle: {names}") from error

    return {
        "metadata": {"schemaVersion": 1, "source": path.as_posix(), "isMock": is_mock},
        "nodes": nodes,
        "edges": edges,
    }


def write_graph(path, graph):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, encoding="utf-8", newline="\n", mode="w", delete=False
        ) as output:
            temporary = Path(output.name)
            json.dump(graph, output, ensure_ascii=False, indent=2)
            output.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode", choices=("mock", "audit"), default="mock")
    args = parser.parse_args()
    try:
        if args.input.resolve() == args.output.resolve():
            raise InvalidMap("input and output must be different files")
        graph = build_graph(args.input, is_mock=args.mode == "mock")
        write_graph(args.output, graph)
    except (InvalidMap, OSError) as error:
        parser.exit(1, f"{args.input}: {error}\n")
    print(f"{args.output}: {len(graph['nodes'])} nodes, {len(graph['edges'])} edges")


if __name__ == "__main__":
    main()
