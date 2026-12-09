"""Normalize K-12 OSPI mathematics metadata and publisher crosswalk rows."""
import argparse
from collections import Counter, defaultdict
from dataclasses import fields
import hashlib
import io
import json
from pathlib import Path
import re

from openpyxl import load_workbook

from knowledge_models import Standard, serialize_table
from wa_math_grade6 import CODE, SHA256, SOURCE_ID, URL, clean, download, extract

K8 = "K-8 and Connections"
HS = "HS and Connections"
CROSS = "Crosswalk"
GRADE = re.compile(r"(?:grade\s*)?(?:0?[1-8]|k|kindergarten)", re.I)
CC_CODE = re.compile(r"(?:CCSS\.Math\.(?:Content\.)?)?(?:[K1-8]|H[S]?[A-Z]?)\.[A-Za-z0-9.-]+", re.I)
ALIASES = {
    "code": {"full code", "2026 math standard code", "standard code", "code"},
    "stage": {"grade level", "course", "course name", "course level", "high school course", "grade/course", "grade level/course", "grade level / course", "grade band"},
    "domain": {"domain"},
    "statement": {"2026 mathematics standard", "2026 math standard"},
}
MAP_FIELDS = ("source_id", "source_sha256", "source_sheet", "source_row",
              "source_url", "grade_or_course", "ccss_codes", "wa_codes",
              "relation", "status")


def safe_label(value):
    return bool(value and len(value) <= 100 and value[0].isalnum()
                and not any(ord(c) < 32 for c in value))


def locate_header(rows, aliases):
    for index, row in enumerate(rows[:10]):
        labels = [clean(v).casefold() for v in row]
        matches = {key: [i for i, label in enumerate(labels) if label in choices]
                   for key, choices in aliases.items()}
        if all(len(indices) == 1 for indices in matches.values()):
            return index, {key: indices[0] for key, indices in matches.items()}
    raise ValueError("Required headers not uniquely found in first ten rows")


def read_rows(sheet):
    if (sheet.max_row or 0) > 20000 or (sheet.max_column or 0) > 200:
        raise ValueError("Unexpected worksheet dimensions")
    return list(sheet.iter_rows(values_only=True))


def normalize_sheet(rows, sheet, stage):
    header, columns = locate_header(rows, ALIASES)
    out = []
    skipped = []
    for index, row in enumerate(rows[header + 1:], header + 2):
        values = {key: clean(row[col]) if col < len(row) else ""
                  for key, col in columns.items()}
        code, grade, domain, statement = (values[k] for k in
                                          ("code", "stage", "domain", "statement"))
        if not any(values.values()):
            continue
        # Non-data rows are accounted for, never silently dropped.
        if not code or not grade or not domain or not statement:
            skipped.append({"row": index, "reason": "incomplete_fields"})
            continue
        if not CODE.fullmatch(code) or not safe_label(grade) or not safe_label(domain):
            skipped.append({"row": index, "reason": "invalid_metadata"})
            continue
        if stage == "K-8":
            if not GRADE.fullmatch(grade):
                skipped.append({"row": index, "reason": "unrecognized_grade"})
                continue
            grade = re.sub(r"^grade\s*", "", grade, flags=re.I)
            grade = "K" if grade.casefold() in ("k", "kindergarten") else str(int(grade))
        out.append(Standard(
            id=f"{SOURCE_ID}:{code}", source_id=SOURCE_ID, source_version="2026",
            source_sha256=SHA256, source_url=URL, source_sheet=sheet,
            source_row=index, external_id=code, country="US", region="US-WA",
            discipline="Mathematics", education_stage=stage, grade_or_course=grade,
            domain=domain, statement_sha256=hashlib.sha256(statement.encode()).hexdigest()
        ).record())
    if not out:
        raise ValueError(f"No records extracted from {sheet}")
    return out, skipped


def code_tokens(cell):
    return [v.strip() for v in re.split(r"[,;\n]+", clean(cell)) if v.strip()]


def normalize_crosswalk(rows, known):
    header, columns = locate_header(rows, {
        "stage": {"grade level"}, "ccss": {"common core code"},
        "wa": {"2026 math standard code"}})
    out, issues = [], []
    for index, row in enumerate(rows[header + 1:], header + 2):
        vals = {key: clean(row[col]) if col < len(row) else ""
                for key, col in columns.items()}
        if not any(vals.values()):
            continue
        wa = code_tokens(vals["wa"])
        cc = code_tokens(vals["ccss"])
        valid_wa = sorted(set(v for v in wa if v in known))
        valid_cc = sorted(set(v for v in cc if CC_CODE.fullmatch(v)))
        complete = bool(wa and cc and all(v in known for v in wa)
                        and all(CC_CODE.fullmatch(v) for v in cc)
                        and safe_label(vals["stage"]))
        if not complete:
            issues.append({"row": index, "reason": "unresolved_or_missing_code",
                           "wa_tokens": len(wa), "wa_resolved_tokens": sum(v in known for v in wa),
                           "ccss_tokens": len(cc), "ccss_recognized_tokens": sum(bool(CC_CODE.fullmatch(v)) for v in cc)})
        out.append(dict(source_id=SOURCE_ID, source_sha256=SHA256, source_sheet=CROSS,
                        source_row=index, source_url=URL,
                        grade_or_course=vals["stage"] if safe_label(vals["stage"]) else "",
                        ccss_codes=";".join(valid_cc), wa_codes=";".join(valid_wa),
                        relation="publisher_crosswalk", status="resolved" if complete else "review"))
    if not out:
        raise ValueError("No crosswalk rows extracted")
    return out, issues


def run(wb):
    krows = read_rows(wb[K8])
    k8, skipped_k8 = normalize_sheet(krows, K8, "K-8")
    hs, skipped_hs = normalize_sheet(read_rows(wb[HS]), HS, "High school")
    records = sorted(k8 + hs, key=lambda r: r["external_id"])
    groups = defaultdict(list)
    for record in records:
        groups[record["external_id"]].append(record)
    ids = set(groups)
    duplicates = []
    for code, group in sorted(groups.items()):
        if len(group) == 1:
            continue
        duplicates.append({
            "external_id": code, "occurrences": [
                {"sheet": r["source_sheet"], "row": r["source_row"]} for r in group],
            "distinct_statement_hashes": len({r["statement_sha256"] for r in group}),
            "distinct_domains": len({r["domain"] for r in group}),
        })
        for r in group:
            r["id"] += f":{r['source_sheet']}:{r['source_row']}"
    if len({r["id"] for r in records}) != len(records):
        raise ValueError("Duplicate internal occurrence identifiers")
    reference = extract(krows, 33)
    actual = [r for r in records if r["education_stage"] == "K-8" and r["grade_or_course"] == "6"]
    key = lambda r: (r["external_id"], r["source_row"], r["statement_sha256"])
    if sorted(map(key, reference)) != sorted(map(key, actual)):
        raise ValueError("Grade 6 regression")
    maps, map_issues = normalize_crosswalk(read_rows(wb[CROSS]), ids)
    ambiguous = {d["external_id"] for d in duplicates}
    for mapping in maps:
        if ambiguous.intersection(mapping["wa_codes"].split(";")):
            if mapping["status"] == "resolved":
                map_issues.append({"row": mapping["source_row"], "reason": "ambiguous_wa_identifier"})
            mapping["status"] = "review"
    output = serialize_table("standards", records, tuple(f.name for f in fields(Standard)))
    output.update(serialize_table("crosswalk", maps, MAP_FIELDS))
    review = {"standard_rows": {K8: skipped_k8, HS: skipped_hs}, "crosswalk_rows": map_issues, "duplicate_external_ids": duplicates}
    output["review.json"] = json.dumps(review, indent=2, sort_keys=True) + "\n"
    report = {
        "status": "review_required" if any((skipped_k8, skipped_hs, map_issues, duplicates)) else "passed",
        "source_id": SOURCE_ID, "source_url": URL, "source_sha256": SHA256,
        "record_count": len(records), "unique_external_ids": len(ids),
        "duplicate_external_id_groups": len(duplicates),
        "unique_internal_ids": len({r["id"] for r in records}),
        "k8_count": len(k8), "high_school_count": len(hs),
        "k8_by_grade": dict(sorted(Counter(r["grade_or_course"] for r in k8).items())),
        "high_school_by_course": dict(sorted(Counter(r["grade_or_course"] for r in hs).items())),
        "domain_count": len({r["domain"] for r in records}),
        "grade6_regression_count": len(actual),
        "crosswalk_rows": len(maps), "crosswalk_resolved": len(maps)-len(map_issues),
        "crosswalk_review": len(map_issues),
        "standard_rows_review": len(skipped_k8)+len(skipped_hs),
        "statement_text_exported": False,
        "relationship_semantics": "Publisher row-level correspondence; not semantic equivalence; no Cartesian expansion",
        "file_sha256": {n: hashlib.sha256(v.encode()).hexdigest() for n, v in output.items()}
    }
    output["validation.json"] = json.dumps(report, indent=2, sort_keys=True) + "\n"
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    wb = load_workbook(io.BytesIO(download()), read_only=True, data_only=True)
    try:
        files = run(wb)
        if files != run(wb):
            raise ValueError("Non-deterministic output")
    finally:
        wb.close()
    args.output.mkdir(parents=True, exist_ok=True)
    for name, value in files.items():
        (args.output / name).write_bytes(value.encode("utf-8"))
    print(files["validation.json"])


if __name__ == "__main__":
    main()
