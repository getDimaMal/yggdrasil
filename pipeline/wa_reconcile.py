"""Reconcile two representations of Washington 2026 without merging nodes."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import unicodedata

WA_SOURCE_SHA = "f64c3f826a34128245b9761ba6d2daad766314944ec9daab2a2727a260cc7f76"
XLSX_EXPORT_SHA = "8ae18dd864261116e21abe03c65dd3b67e5fbc3eaef016a824b93a4078cc5f2e"
CASE_EXPORT_SHA = "e639a662bb07a209fc730b7fb199abb5b70d36b02b445b7b0df672b4f14e88d5"
CASE_ROOT = "891e4b6c-bcad-5e26-874d-211b247fa3b4"
SHA_PATTERN = re.compile(r"[0-9a-f]{64}")


def code_key(value):
    return unicodedata.normalize("NFC", value or "").strip().casefold()


def read_verified(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Unexpected input digest: {path.name}")
    return json.loads(data)


def reconcile(xlsx, case):
    if len({r["id"] for r in xlsx}) != len(xlsx):
        raise ValueError("Duplicate XLSX occurrence IDs")
    selected = [r for r in case if r["framework_id"] == CASE_ROOT
                and r["normalized_type"] == "Standard"]
    if not xlsx or not selected:
        raise ValueError("No comparable records")
    if len({r["id"] for r in selected}) != len(selected):
        raise ValueError("Duplicate CASE IDs")
    by_code, by_hash = defaultdict(set), defaultdict(set)
    lookup = {r["id"]: r for r in selected}
    for r in selected:
        for field in ("statement_code", "alternate_code"):
            key = code_key(r.get(field))
            if key:
                by_code[key].add(r["id"])
        digest = r.get("description_sha256", "")
        if SHA_PATTERN.fullmatch(digest):
            by_hash[digest].add(r["id"])
    records = []
    supported, candidates = set(), set()
    for r in sorted(xlsx, key=lambda v: v["id"]):
        digest = r["statement_sha256"]
        if not SHA_PATTERN.fullmatch(digest):
            raise ValueError("Invalid XLSX statement hash")
        code_ids = by_code.get(code_key(r["external_id"]), set())
        hash_ids = by_hash.get(digest, set())
        both = code_ids & hash_ids
        if len(both) == 1:
            status, chosen = "code_and_hash_unique", both
            supported.update(both)
        elif both:
            status, chosen = "code_and_hash_multiple", both
        elif code_ids and hash_ids:
            status, chosen = "code_hash_conflict", code_ids | hash_ids
        elif code_ids:
            status, chosen = "code_only", code_ids
        elif hash_ids:
            status, chosen = "hash_only", hash_ids
        else:
            status, chosen = "unmatched", set()
        candidates.update(chosen)
        records.append({"xlsx_id": r["id"], "xlsx_code": r["external_id"],
                        "xlsx_context": r["grade_or_course"],
                        "xlsx_source_sheet": r["source_sheet"], "xlsx_source_row": r["source_row"],
                        "status": status, "code_candidate_ids": sorted(code_ids),
                        "hash_candidate_ids": sorted(hash_ids),
                        "candidate_ids": sorted(chosen)})
    reverse = []
    for ident in sorted(lookup):
        row = lookup[ident]
        reverse.append({"case_id": ident, "case_uuid": row["case_uuid"],
                        "statement_code": row["statement_code"],
                        "status": "code_and_hash_unique_candidate" if ident in supported else
                        "other_candidate" if ident in candidates else "no_xlsx_candidate"})
    classes = dict(sorted(Counter(r["status"] for r in records).items()))
    code_groups = defaultdict(list)
    for r in records:
        code_groups[r["xlsx_code"]].append(r)
    group_classes = Counter()
    for group in code_groups.values():
        statuses = {r["status"] for r in group}
        group_classes[next(iter(statuses)) if len(statuses) == 1 else "mixed"] += 1
    report = {"xlsx_occurrences": len(xlsx), "xlsx_external_code_groups": len(code_groups),
              "case_standard_nodes": len(selected), "occurrence_classes": classes,
              "external_code_group_classes": dict(sorted(group_classes.items())),
              "case_reverse_classes": dict(sorted(Counter(r["status"] for r in reverse).items())),
              "unique_code_and_hash_occurrences": classes.get("code_and_hash_unique", 0),
              "semantic_equivalence_verified": False, "nodes_merged": 0,
              "note": "Same-source reconciliation, not an independent semantic accuracy test. Unmatched nodes are not demonstrated knowledge gaps."}
    return {"reconciliation.json": records, "case_coverage.json": reverse,
            "review.json": [r for r in records if r["status"] != "code_and_hash_unique"],
            "summary.json": report}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--xlsx", type=Path, required=True)
    p.add_argument("--case", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    xlsx = read_verified(a.xlsx, XLSX_EXPORT_SHA)
    case = read_verified(a.case, CASE_EXPORT_SHA)
    if len(xlsx) != 728 or len(case) != 4117:
        raise ValueError("Unexpected reference counts")
    if any(r["source_sha256"] != WA_SOURCE_SHA for r in xlsx):
        raise ValueError("Unexpected XLSX version")
    result = reconcile(xlsx, case)
    if result != reconcile(xlsx, case):
        raise ValueError("Non-deterministic reconciliation")
    a.output.mkdir(parents=True, exist_ok=True)
    for name, value in result.items():
        (a.output / name).write_bytes((json.dumps(value, indent=2, sort_keys=True) + "\n").encode())
    print(json.dumps(result["summary.json"], indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
