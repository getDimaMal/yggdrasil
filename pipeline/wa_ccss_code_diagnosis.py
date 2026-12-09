"""Diagnose unresolved Common Core codes using independent source text evidence.

Exact-text candidates are separate from the accepted reference labels. Neither
retrieval scores nor inferred code aliases enter the candidate identification.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import io
import json
from pathlib import Path
import re
import unicodedata

from openpyxl import load_workbook
from wa_math_grade6 import download, clean
from wa_math_k12 import locate_header, code_tokens, CROSS
from wa_ccss_lexical import CCSS_ROOT, CROSS_SHA, load_ccss_texts, evaluate, code_key
from wa_ccss_reference_audit import audit_rows, RANKINGS_SHA
from wa_reconcile import read_verified, XLSX_EXPORT_SHA, CASE_EXPORT_SHA


def canonical_text(text):
    # Only canonical Unicode and whitespace changes; preserve mathematics,
    # punctuation, case, negation and numerals.
    return " ".join(unicodedata.normalize("NFC", text).split())


def code_shape(code):
    return re.sub(r"[A-Za-z]+|\d+", lambda m: "N" if m.group().isdigit() else "A", code)[:100]


def diagnose(rows, audit, case_rows, texts, rankings):
    row_index = {r["source_row"]: r for r in audit}
    exact, normalized = defaultdict(set), defaultdict(set)
    for ident, text in texts.items():
        if text.strip():
            exact[text.strip()].add(ident)
            normalized[canonical_text(text)].add(ident)
    codes = {r["id"]: {code_key(r.get(f) or "") for f in
                     ("statement_code", "alternate_code")} - {""} for r in case_rows}
    output, candidates, shapes = [], defaultdict(set), Counter()
    for row, wa_tokens, cc_tokens, text in rows:
        prior = row_index[row]
        if "ccss_code_not_found" not in prior["reasons"]:
            continue
        for token, detail in zip(cc_tokens, prior["ccss_resolution"]):
            if detail["status"] == "ccss_code_not_found":
                shapes[code_shape(token)] += 1
        raw_hits = exact.get(text.strip(), set()) if text.strip() else set()
        norm_hits = normalized.get(canonical_text(text), set()) if text.strip() else set()
        if not text.strip():
            classification = "missing_reference_text"
        elif len(norm_hits) > 1:
            classification = "ambiguous_text"
        elif len(raw_hits) == 1:
            classification = "unique_exact_text"
        elif len(norm_hits) == 1:
            classification = "unique_whitespace_normalized_text"
        else:
            classification = "no_exact_text_candidate"
        eligible = (len(cc_tokens) == 1 and len(norm_hits) == 1 and
                    set(prior["reasons"]) == {"ccss_code_not_found"} and
                    prior["wa_code"] in rankings["tfidf"])
        if eligible:
            candidates[prior["wa_code"]].update(norm_hits)
        output.append({
            "source_row": row, "wa_code": prior["wa_code"],
            "classification": classification,
            "reference_text_sha256": hashlib.sha256(text.encode()).hexdigest() if text else "",
            "candidate_case_ids": sorted(norm_hits),
            "candidate_code_keys": {i: sorted(codes[i]) for i in sorted(norm_hits)},
            "provisional_reference_eligible": eligible,
            "status": "review",
        })
    # Keep provisional queries separate; exclude queries already in the original benchmark.
    accepted = {r["wa_code"] for r in audit if r["status"] == "eligible"}
    novel = {q: ids for q, ids in candidates.items() if q not in accepted}
    report = {
        "unresolved_code_rows": len(output),
        "text_evidence_classes": dict(sorted(Counter(r["classification"] for r in output).items())),
        "missing_code_shapes": dict(sorted(shapes.items())),
        "provisional_query_count": len(candidates),
        "novel_provisional_query_count": len(novel),
        "provisional_metrics": {method: evaluate(ranking, novel)[0]
                                for method, ranking in rankings.items()} if novel else {},
        "accepted_reference_changed": False,
        "statement_text_exported": False,
        "semantic_equivalence_verified": False,
        "note": "Text-identical targets are review candidates only; source code mismatch remains unresolved.",
    }
    return report, output, {q: sorted(v) for q,v in sorted(novel.items())}


def load_rows():
    wb = load_workbook(io.BytesIO(download()), read_only=True, data_only=True)
    try:
        rows = list(wb[CROSS].iter_rows(values_only=True))
        header, cols = locate_header(rows, {"stage":{"grade level"},
            "ccss":{"common core code"}, "wa":{"2026 math standard code"},
            "text":{"common core standard"}})
        out = []
        for rownum, row in enumerate(rows[header+1:], header+2):
            vals = {key: clean(row[col]) for key,col in cols.items()}
            if any(vals[k] for k in ("stage", "ccss", "wa")):
                out.append((rownum, code_tokens(vals["wa"]),
                            code_tokens(vals["ccss"]), vals["text"]))
        return out
    finally:
        wb.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("xlsx", "crosswalk", "case", "rankings", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    a = parser.parse_args()
    records = read_verified(a.xlsx, XLSX_EXPORT_SHA)
    case = read_verified(a.case, CASE_EXPORT_SHA)
    maps = read_verified(a.crosswalk, CROSS_SHA)
    rankings = read_verified(a.rankings, RANKINGS_SHA)
    raw = load_rows()
    summary, audit, _, _ = audit_rows([r[:3] for r in raw],records,case,maps,rankings)
    if summary["review_reasons"].get("ccss_code_not_found") != 196:
        raise ValueError("Unresolved-code cohort changed")
    targets = [r for r in case if r["framework_id"] == CCSS_ROOT
               and r["normalized_type"] == "Standard" and r["description_sha256"]]
    texts = load_ccss_texts(targets)
    result = diagnose(raw, audit, targets, texts, rankings)
    if result != diagnose(raw, audit, targets, texts, rankings):
        raise ValueError("Non-deterministic diagnosis")
    a.output.mkdir(parents=True, exist_ok=True)
    for name,value in zip(("summary.json","code_diagnosis.json","provisional_reference.json"),result):
        (a.output/name).write_text(json.dumps(value,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(json.dumps(result[0],indent=2,sort_keys=True))


if __name__ == "__main__":
    main()
