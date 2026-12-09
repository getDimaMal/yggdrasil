"""Audit all publisher crosswalk rows, including those excluded from benchmark v1.

Rankings are frozen from the earlier experiment. Re-read pinned source cells
to avoid the lossy filtering of the first adapter. No texts are exported.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import io
import json
from pathlib import Path

from openpyxl import load_workbook
from wa_math_grade6 import download, clean
from wa_math_k12 import locate_header, code_tokens, CROSS
from wa_ccss_lexical import code_key, make_reference, evaluate, CCSS_ROOT, CROSS_SHA
from wa_reconcile import read_verified, XLSX_EXPORT_SHA, CASE_EXPORT_SHA

RANKINGS_SHA = "3c523df676ab1b53aca467c2d04e27fd9e7e3f887e4459139aba55e48993059c"


def audit_rows(raw_rows, records, case, old_maps, rankings):
    primary = defaultdict(set)
    alternate = defaultdict(set)
    types = {}
    for r in case:
        if r["framework_id"] != CCSS_ROOT or r["normalized_type"] == "Framework":
            continue
        ident = r["id"]
        types[ident] = r["normalized_type"]
        for field, index in (("statement_code", primary), ("alternate_code", alternate)):
            key = code_key(r.get(field) or "")
            if key:
                index[key].add(ident)
    wa = defaultdict(list)
    for r in records:
        wa[r["external_id"]].append(r)
    old = {r["source_row"]: r for r in old_maps}
    if len(old) != len(old_maps):
        raise ValueError("Duplicate prior crosswalk source row")
    query_keys = set(rankings["tfidf"])
    if any(set(r) != query_keys for r in rankings.values()):
        raise ValueError("Inconsistent frozen query sets")
    case_standard = [r for r in case if r["framework_id"] == CCSS_ROOT
                     and r["normalized_type"] == "Standard" and r["description_sha256"]]
    standard_ids = {r['id'] for r in case_standard}
    old_gold, _ = make_reference(old_maps, dict.fromkeys(query_keys), case_standard)
    result, new_gold = [], defaultdict(set)
    for row, wa_tokens, cc_tokens in raw_rows:
        if row not in old:
            raise ValueError("Unexpected crosswalk row")
        reasons = set()
        if len(set(wa_tokens)) != 1:
            reasons.add("wa_missing_or_multiple_codes")
        if not cc_tokens:
            reasons.add("ccss_missing_code")
        wa_code = wa_tokens[0] if len(set(wa_tokens)) == 1 else None
        occurrences = wa.get(wa_code, [])
        if not occurrences:
            reasons.add("wa_code_not_found")
        elif len({(r["statement_sha256"], r["domain"]) for r in occurrences}) != 1:
            reasons.add("wa_content_or_domain_conflict")
        elif wa_code not in query_keys:
            reasons.add("wa_query_missing")
        else:
            contexts = {(r["education_stage"], r["grade_or_course"]) for r in occurrences}
            if len(contexts) != len(occurrences):
                reasons.add("wa_repeated_context")
        targets = set()
        cc_details = []
        for token in cc_tokens:
            key = code_key(token)
            matches = primary.get(key, set()) | alternate.get(key, set())
            standards = {i for i in matches if types[i] == "Standard"}
            if not matches:
                status = "ccss_code_not_found"
            elif len(matches) != 1:
                status = "ccss_code_ambiguous"
            elif not standards:
                status = "ccss_nonstandard_target"
            elif not standards <= standard_ids:
                status = "ccss_target_not_in_corpus"
            else:
                status = "unique_standard"
                targets.update(standards)
            if status != "unique_standard":
                reasons.add(status)
            cc_details.append({"token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                               "status": status, "candidate_case_ids": sorted(matches)})
        # Do not turn a set of possible targets into accepted positives.
        eligible = not reasons and bool(targets)
        if eligible:
            new_gold[wa_code].update(targets)
        result.append({"source_row": row, "wa_code": wa_code if wa_code in wa else None,
                       "wa_occurrence_ids": sorted(r["id"] for r in occurrences),
                       "wa_token_count": len(wa_tokens), "ccss_token_count": len(cc_tokens),
                       "ccss_resolution": cc_details, "reference_case_ids": sorted(targets),
                       "status": "eligible" if eligible else "review",
                       "reasons": sorted(reasons)})
    if {r["source_row"] for r in result} != set(old) or len(result) != len(old):
        raise ValueError("Crosswalk row coverage mismatch")
    # Original positives must never disappear silently: stricter rules can
    # invalidate some old positives, which are explicitly reported.
    lost = {q: sorted(gold - new_gold.get(q, set())) for q, gold in old_gold.items()
            if gold - new_gold.get(q, set())}
    novel = {q: gold for q, gold in new_gold.items() if q not in old_gold}
    cohorts = {"original": old_gold, "newly_eligible_queries": novel,
               "expanded": dict(new_gold)}
    metrics = {name: {method: evaluate(ranking, gold)[0] for method, ranking in rankings.items()}
               for name, gold in cohorts.items() if gold}
    summary = {"crosswalk_rows": len(result),
               "eligible_rows": sum(r["status"] == "eligible" for r in result),
               "review_rows": sum(r["status"] == "review" for r in result),
               "review_reasons": dict(sorted(Counter(reason for r in result for reason in r["reasons"]).items())),
               "cohort_query_counts": {name: len(gold) for name, gold in cohorts.items()},
               "original_queries_with_lost_positives": len(lost),
               "metrics": metrics, "rankings_frozen": True,
               "crosswalk_used_in_ranking": False, "statement_text_exported": False,
               "semantic_equivalence_verified": False}
    return summary, result, {q: sorted(v) for q,v in new_gold.items()}, lost


def load_rows():
    wb = load_workbook(io.BytesIO(download()), read_only=True, data_only=True)
    try:
        rows = list(wb[CROSS].iter_rows(values_only=True))
        header, cols = locate_header(rows, {"stage":{"grade level"},
            "ccss":{"common core code"}, "wa":{"2026 math standard code"}})
        out = []
        for rownum, row in enumerate(rows[header+1:], header+2):
            vals = {key: clean(row[col]) for key,col in cols.items()}
            if any(vals.values()):
                out.append((rownum, code_tokens(vals["wa"]), code_tokens(vals["ccss"])))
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
    result = audit_rows(raw, records, case, maps, rankings)
    if result != audit_rows(raw, records, case, maps, rankings):
        raise ValueError("Non-deterministic crosswalk audit")
    a.output.mkdir(parents=True, exist_ok=True)
    for name, value in zip(("summary.json","row_audit.json","expanded_reference.json","lost_original_positives.json"),result):
        (a.output/name).write_text(json.dumps(value, indent=2, sort_keys=True)+"\n",encoding="utf-8")
    print(json.dumps(result[0], indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
