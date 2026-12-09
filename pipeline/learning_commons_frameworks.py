"""Extract selected mathematics frameworks and original hierarchy as metadata.

Do not infer equivalence or redistribute statement descriptions. Frameworks
are selected by root identifier, not jurisdiction or isCurrent.
"""
import argparse
from collections import Counter, defaultdict, deque
import hashlib
import json
from pathlib import Path
import urllib.request

from learning_commons_probe import URL, RELEASE, CC_BY, MAX_LINE
from knowledge_models import serialize_table

ROOTS = {
    "6becf2d7-2232-5ead-983f-9f0a4de24ab7": "CCSS",
    "99fe6155-0533-5f65-bba7-dda76ad3fb7a": "VA-2023",
    "891e4b6c-bcad-5e26-874d-211b247fa3b4": "WA-2026",
}
NODES_SHA = "8ae4e62a17659116eebaf40d12d9f28d46be1487dfe357bd42a6c77368ed71f0"
REL_URL = URL.replace("/nodes.jsonl", "/relationships.jsonl")
REL_SHA = "e8ce6bc06d1befff9cd77bb705fd6fd4a02afd5adf20b34c50430c138a54435b"
NODE_FIELDS = ("id", "framework_id", "framework_key", "case_uuid", "case_uri",
               "statement_code", "alternate_code", "statement_type",
               "normalized_type", "grades", "jurisdiction", "description_sha256",
               "license", "attribution", "author", "source_version")
EDGE_FIELDS = ("id", "framework_id", "source_id", "target_id", "relation",
               "license", "attribution", "author")


def stream(url, consume, maximum, expected=None):
    digest = hashlib.sha256()
    size = 0
    req = urllib.request.Request(url, headers={"User-Agent": "Yggdrasil-framework-import/0.3"})
    with urllib.request.urlopen(req, timeout=60) as response:
        if response.geturl() != url:
            raise ValueError("Unexpected redirect")
        while line := response.readline(MAX_LINE + 1):
            size += len(line)
            if size > maximum or len(line) > MAX_LINE:
                raise ValueError("Download exceeds configured limits")
            digest.update(line)
            if line.strip():
                consume(json.loads(line))
    sha = digest.hexdigest()
    if expected and sha != expected:
        raise ValueError("Pinned source digest mismatch")
    return {"url": url, "sha256": sha, "size_bytes": size}


def strval(p, name):
    val = p.get(name)
    return "" if val is None else str(val)


def grades(p):
    value = p.get("gradeLevel") or []
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, list):
        raise ValueError("Invalid gradeLevel")
    return ";".join(str(x) for x in value)


def rights(p):
    return p.get("license") == CC_BY and bool(p.get("attributionStatement"))


def build(nodes, relations, roots):
    adjacency = defaultdict(set)
    incoming = defaultdict(set)
    for e in relations:
        a, b = e["source_id"], e["target_id"]
        adjacency[a].add(b)
        incoming[b].add(a)
    owner = {}
    for root, key in sorted(roots.items()):
        if root not in nodes:
            raise ValueError("Selected root not found")
        todo = [root]
        visited = set()
        while todo:
            ident = todo.pop()
            if ident in visited:
                continue
            if ident not in nodes:
                raise ValueError("Dangling child of selected framework")
            if ident in owner and owner[ident] != root:
                raise ValueError("Item reachable from multiple selected frameworks")
            if ident in roots and ident != root:
                raise ValueError("Nested selected framework root")
            visited.add(ident)
            owner[ident] = root
            todo.extend(adjacency[ident])
        if len(visited) <= 1:
            raise ValueError("No items reachable from selected framework")
        # Topological check, preserving all original parent links.
        degrees = {i: len(incoming[i] & visited) for i in visited}
        q = deque(i for i in visited if degrees[i] == 0)
        processed = 0
        while q:
            i = q.popleft()
            processed += 1
            for child in adjacency[i]:
                degrees[child] -= 1
                if degrees[child] == 0:
                    q.append(child)
        if processed != len(visited):
            raise ValueError("Cycle in selected hierarchy")
    records, edges, review = [], [], []
    for ident, root in sorted(owner.items()):
        p = nodes[ident]
        if not rights(p):
            review.append({"id": ident, "reason": "item_license_or_attribution_missing"})
            continue
        desc = strval(p, "description").strip()
        records.append(dict(id=ident, framework_id=root, framework_key=roots[root],
            case_uuid=strval(p, "caseIdentifierUUID"), case_uri=strval(p, "caseIdentifierURI"),
            statement_code=strval(p, "statementCode"), alternate_code=strval(p, "alternateStatementCode"),
            statement_type=strval(p, "statementType"),
            normalized_type="Framework" if ident == root else strval(p, "normalizedStatementType"),
            grades=grades(p), jurisdiction=strval(p, "jurisdiction"),
            description_sha256=hashlib.sha256(desc.encode()).hexdigest() if desc else "",
            license=strval(p, "license"), attribution=strval(p, "attributionStatement"),
            author=strval(p, "author"), source_version=RELEASE))
    allowed = {r["id"] for r in records}
    seen = set()
    for e in relations:
        a, b = e["source_id"], e["target_id"]
        if a not in owner:
            continue
        if a not in allowed or b not in allowed or not rights(e["properties"]):
            review.append({"id": e["id"], "reason": "edge_or_endpoint_rights_missing"})
            continue
        if e["id"] in seen:
            raise ValueError("Duplicate relationship identifier")
        seen.add(e["id"])
        p = e["properties"]
        edges.append(dict(id=e["id"], framework_id=owner[a], source_id=a,
            target_id=b, relation="hasChild", license=strval(p, "license"),
            attribution=strval(p, "attributionStatement"), author=strval(p, "author")))
    edges.sort(key=lambda e: e["id"])
    counts = {}
    for root, key in sorted(roots.items()):
        group = [r for r in records if r["framework_id"] == root]
        if len(group) < 2:
            raise ValueError("No licensed items for selected framework")
        counts[key] = {"exported_nodes": len(group),
                       "types": dict(Counter(r["normalized_type"] for r in group)),
                       "hierarchy_edges": sum(e["framework_id"] == root for e in edges)}
    return records, edges, sorted(review, key=lambda r: (r["id"], r["reason"])), counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    nodes = {}
    rel = []
    def consume_node(n):
        p = n["properties"]
        labels = n["labels"]
        if p.get("academicSubject") != "Mathematics" or not (
                "StandardsFramework" in labels or "StandardsFrameworkItem" in labels):
            return
        if p.get("jurisdiction") not in ("Washington", "Virginia", "Multi-State"):
            return
        ident = n["identifier"]
        if ident in nodes:
            raise ValueError("Duplicate node identifier")
        nodes[ident] = p
    node_report = stream(URL, consume_node, 512 * 1024 * 1024, NODES_SHA)
    def consume_edge(e):
        if e.get("label") != "hasChild" or e.get("source_identifier") not in nodes:
            return
        rel.append(dict(id=e["identifier"], source_id=e["source_identifier"],
                        target_id=e["target_identifier"], properties=e["properties"]))
    edge_report = stream(REL_URL, consume_edge, 2 * 1024 * 1024 * 1024, REL_SHA)
    result = build(nodes, rel, ROOTS)
    if result != build(nodes, rel, ROOTS):
        raise ValueError("Non-deterministic framework extraction")
    records, edges, review, counts = result
    files = serialize_table("framework_nodes", records, NODE_FIELDS)
    files.update(serialize_table("hierarchy_edges", edges, EDGE_FIELDS))
    files["rights_review.json"] = json.dumps(review, indent=2, sort_keys=True) + "\n"
    report = {"release": RELEASE, "sources": [node_report, edge_report],
              "frameworks": counts, "exported_nodes": len(records),
              "hierarchy_edges": len(edges), "rights_review_items": len(review),
              "status": "review_required" if review else "passed",
              "statement_text_exported": False, "semantic_matching_performed": False,
              "relationships_digest_pinned": True,
              "file_sha256": {n: hashlib.sha256(v.encode()).hexdigest() for n,v in files.items()}}
    files["validation.json"] = json.dumps(report, indent=2, sort_keys=True) + "\n"
    args.output.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (args.output / name).write_bytes(data.encode("utf-8"))
    print(files["validation.json"])


if __name__ == "__main__":
    main()
