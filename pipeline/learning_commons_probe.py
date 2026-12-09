"""Inspect versioned Learning Commons mathematics frameworks without exporting texts."""
import hashlib
import json
from collections import Counter
from pathlib import Path
import sys
import urllib.request

RELEASE = "v1.17.0"
URL = f"https://cdn.learningcommons.org/knowledge-graph/{RELEASE}/exports/nodes.jsonl?ref=docs_curl"
MAX_BYTES = 512 * 1024 * 1024
MAX_LINE = 2 * 1024 * 1024
CC_BY = "https://creativecommons.org/licenses/by/4.0/"


def inspect():
    digest = hashlib.sha256()
    size = 0
    counts = Counter()
    math_types = Counter()
    frameworks = []
    request = urllib.request.Request(URL, headers={"User-Agent": "Yggdrasil-source-probe/0.2"})
    with urllib.request.urlopen(request, timeout=60) as response:
        if response.geturl() != URL:
            raise ValueError("Unexpected source redirect")
        while True:
            line = response.readline(MAX_LINE + 1)
            if not line:
                break
            size += len(line)
            if size > MAX_BYTES or len(line) > MAX_LINE:
                raise ValueError("Source exceeded inspection bounds")
            digest.update(line)
            if not line.strip():
                continue
            node = json.loads(line)
            if node.get("type") != "node" or not isinstance(node.get("properties"), dict):
                raise ValueError("Unexpected node schema")
            labels = node.get("labels", [])
            counts.update(labels)
            props = node["properties"]
            if props.get("academicSubject") != "Mathematics":
                continue
            math_types.update(labels)
            if "StandardsFramework" not in labels:
                continue
            frameworks.append({
                "identifier": node["identifier"],
                "case_uuid": props.get("caseIdentifierUUID"),
                "case_uri": props.get("caseIdentifierURI"),
                "name": props.get("name"),
                "jurisdiction": props.get("jurisdiction"),
                "is_current": props.get("isCurrent"),
                "adoption_status": props.get("adoptionStatus"),
                "date_modified": props.get("dateModified"),
                "license": props.get("license"),
                "attribution": props.get("attributionStatement"),
                "author": props.get("author"),
            })
    if not frameworks or not math_types.get("StandardsFrameworkItem"):
        raise ValueError("Mathematics records not found")
    frameworks.sort(key=lambda f: (str(f["jurisdiction"]), str(f["name"]), f["identifier"]))
    if len({f["identifier"] for f in frameworks}) != len(frameworks):
        raise ValueError("Duplicate framework identifiers")
    allowed = [f for f in frameworks if f["license"] == CC_BY and f["attribution"]]
    summary = {"release": RELEASE, "source_url": URL, "sha256": digest.hexdigest(),
               "size_bytes": size, "node_label_counts": dict(counts),
               "math_label_counts": dict(math_types), "math_framework_count": len(frameworks),
               "cc_by_attributed_framework_count": len(allowed),
               "current_math_jurisdictions": sorted({str(f["jurisdiction"]) for f in allowed if f["is_current"] is True}),
               "candidate_frameworks": [f for f in allowed if f["jurisdiction"] in ("Virginia", "Washington", "Multi-State")],
               "statement_text_exported": False,
               "note": "Framework licensing alone is not sufficient; item-level rights must be checked before export."}
    return summary, frameworks


if __name__ == "__main__":
    output = Path(sys.argv[1])
    summary, frameworks = inspect()
    output.mkdir(parents=True, exist_ok=True)
    for name, data in (("source_report.json", summary), ("frameworks.json", frameworks)):
        (output / name).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))
