"""Classify repeated source codes and build a conservative crosswalk review queue.

An identical normalized statement hash and domain under the same external code
supports a source-level identity candidate, not equivalence to Yggdrasil or CCSS.
All source occurrences remain in the upstream export.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import io
import json
from pathlib import Path

from openpyxl import load_workbook
from wa_math_grade6 import download
from wa_math_k12 import run


def audit(records, mappings, review):
    groups = defaultdict(list)
    for record in records:
        groups[record["external_id"]].append(record)
    identities = []
    queue = []
    kinds = {}
    for code, rows in sorted(groups.items()):
        signatures = {(r["statement_sha256"], r["domain"]) for r in rows}
        contexts = {(r["education_stage"], r["grade_or_course"]) for r in rows}
        if len(rows) == 1:
            kind = "single_occurrence"
        elif len(signatures) != 1:
            kind = "content_or_domain_conflict"
        elif len(contexts) == len(rows):
            kind = "identical_content_distinct_contexts"
        else:
            kind = "identical_content_repeated_context"
        kinds[code] = kind
        identity = {
            "external_id": code,
            "classification": kind,
            "occurrence_ids": sorted(r["id"] for r in rows),
            "contexts": [list(c) for c in sorted(contexts)],
            "distinct_statement_hashes": len({r["statement_sha256"] for r in rows}),
            "distinct_domains": len({r["domain"] for r in rows}),
            "status": "review" if kind in ("content_or_domain_conflict",
                                           "identical_content_repeated_context") else "candidate",
        }
        identities.append(identity)
        if identity["status"] == "review":
            queue.append({"kind": "source_identity", "external_id": code,
                          "reason": kind, "occurrence_ids": identity["occurrence_ids"]})

    reasons = defaultdict(set)
    for issue in review["crosswalk_rows"]:
        reasons[issue["row"]].add(issue["reason"])
    audited = []
    for mapping in mappings:
        row = mapping["source_row"]
        codes = [c for c in mapping["wa_codes"].split(";") if c]
        issues = set(reasons[row])
        if mapping["status"] == "review" and not issues:
            issues.add("upstream_review")
        # Only remove the specific ambiguity caused by repeats across distinct
        # course contexts with identical content and domain. Keep all other issues.
        if issues == {"ambiguous_wa_identifier"} and codes and all(
                kinds.get(c) in ("single_occurrence", "identical_content_distinct_contexts")
                for c in codes):
            issues.clear()
            status = "source_identity_candidate"
        elif issues:
            status = "review"
        else:
            status = "structurally_resolved"
        audited.append({"source_row": row, "wa_codes": codes,
                        "ccss_codes": [c for c in mapping["ccss_codes"].split(";") if c],
                        "relation": "publisher_crosswalk", "status": status,
                        "reasons": sorted(issues)})
        if status == "review":
            queue.append({"kind": "crosswalk", "source_row": row,
                          "reasons": sorted(issues)})
    for sheet, issues in sorted(review["standard_rows"].items()):
        for issue in issues:
            queue.append({"kind": "standard_row", "source_sheet": sheet, **issue})
    report = {
        "source_occurrences": len(records),
        "source_code_groups": len(identities),
        "identity_classes": dict(sorted(Counter(kinds.values()).items())),
        "crosswalk_classes": dict(sorted(Counter(r["status"] for r in audited).items())),
        "remaining_review_items": len(queue),
        "review_by_kind": dict(sorted(Counter(r["kind"] for r in queue).items())),
        "crosswalk_review_reasons": dict(sorted(Counter(reason for r in audited
            for reason in r["reasons"]).items())),
        "semantic_equivalence_verified": False,
        "source_occurrences_deleted": 0,
        "main_graph_modified": False,
    }
    return {"identity_candidates.json": identities, "crosswalk_audit.json": audited,
            "audit_queue.json": queue, "audit_summary.json": report}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    wb = load_workbook(io.BytesIO(download()), read_only=True, data_only=True)
    try:
        base = run(wb)
    finally:
        wb.close()
    inputs = [json.loads(base[name]) for name in
              ("standards.json", "crosswalk.json", "review.json")]
    result = audit(*inputs)
    if result != audit(*inputs):
        raise ValueError("Non-deterministic audit")
    args.output.mkdir(parents=True, exist_ok=True)
    for name, value in result.items():
        (args.output / name).write_bytes(
            (json.dumps(value, indent=2, sort_keys=True) + "\n").encode())
    print(json.dumps(result["audit_summary.json"], indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
