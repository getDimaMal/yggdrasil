"""Evaluate a lexical retrieval baseline against publisher crosswalk positives.

Source statements are processed in memory; only identifiers, scores and metrics
are exported. No crosswalk data is used to fit or rank the retrieval model.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import io
import json
import math
from pathlib import Path
import re
import unicodedata

from openpyxl import load_workbook
from wa_math_grade6 import download, clean
from wa_reconcile import read_verified, XLSX_EXPORT_SHA, CASE_EXPORT_SHA
from learning_commons_frameworks import stream, URL, NODES_SHA, rights

CROSS_SHA = "f01c847c69118c14321781b8681d6624f2f6ec2aff0aa2917fdf772cc92a567f"
CCSS_ROOT = "6becf2d7-2232-5ead-983f-9f0a4de24ab7"
KS = (1, 5, 10)
TOKEN = re.compile(r"\d+(?:\.\d+)?|[^\W\d_]+|[+−×÷=<>≤≥^/%]", re.UNICODE)


def code_key(code):
    code = unicodedata.normalize("NFC", code).strip().upper()
    return re.sub(r"^CCSS\.MATH\.(?:CONTENT\.)?", "", code)


def features(text):
    tokens = TOKEN.findall(unicodedata.normalize("NFKC", text).casefold())
    return Counter(["u:" + t for t in tokens] +
                   ["b:" + a + " " + b for a, b in zip(tokens, tokens[1:])])


def lexical_rank(corpus, queries):
    counts = {i: features(text) for i, text in corpus.items()}
    df = Counter(t for bag in counts.values() for t in bag)
    idf = {t: math.log((1 + len(corpus)) / (1 + n)) + 1 for t, n in df.items()}

    def vector(bag):
        v = {t: (1 + math.log(n)) * idf[t] for t, n in bag.items() if t in idf}
        norm = math.sqrt(sum(w*w for w in v.values()))
        return {t: w/norm for t,w in v.items()} if norm else {}

    docs = {i: vector(bag) for i, bag in counts.items()}
    result = {}
    for q, text in sorted(queries.items()):
        vec = vector(features(text))
        scores = [(i, sum(w * doc.get(t, 0.0) for t,w in vec.items()))
                  for i, doc in docs.items()]
        # No arbitrary zero-score matches.
        result[q] = sorted(((i, round(s, 12)) for i,s in scores if s > 0),
                           key=lambda pair: (-pair[1], pair[0]))[:max(KS)]
    return result


def make_reference(maps, queries, case_rows):
    by_code = defaultdict(set)
    for row in case_rows:
        for field in ("statement_code", "alternate_code"):
            key = code_key(row.get(field) or "")
            if key:
                by_code[key].add(row["id"])
    positives = defaultdict(set)
    excluded = Counter()
    for row in maps:
        if row["status"] != "resolved":
            excluded["upstream_review"] += 1
            continue
        wa = [c for c in row["wa_codes"].split(";") if c]
        cc = [c for c in row["ccss_codes"].split(";") if c]
        if len(wa) != 1 or not cc:
            excluded["not_single_wa_code_or_missing_ccss"] += 1
            continue
        if wa[0] not in queries:
            excluded["wa_text_conflict_or_missing"] += 1
            continue
        resolved = [by_code[code_key(code)] for code in cc]
        if any(len(ids) != 1 for ids in resolved):
            excluded["ccss_code_not_unique"] += 1
            continue
        positives[wa[0]].update(i for ids in resolved for i in ids)
    return dict(positives), dict(sorted(excluded.items()))


def evaluate(rankings, reference):
    if not reference:
        raise ValueError("No eligible publisher reference queries")
    totals = Counter()
    rows = []
    for code, gold in sorted(reference.items()):
        predicted = [i for i, s in rankings.get(code, [])]
        first = next((n for n,i in enumerate(predicted, 1) if i in gold), None)
        totals["rr_at_10"] += 1/first if first else 0
        for k in KS:
            hits = len(set(predicted[:k]) & gold)
            totals[f"hit_at_{k}"] += bool(hits)
            totals[f"recall_at_{k}"] += hits / len(gold)
        rows.append({"wa_code": code, "reference_case_ids": sorted(gold),
                     "ranked_candidates": [{"case_id": i, "score": s}
                                           for i,s in rankings.get(code, [])],
                     "first_reference_rank": first})
    n = len(reference)
    return {key: round(value/n, 6) for key,value in sorted(totals.items())}, rows


def load_wa_texts(records):
    wb = load_workbook(io.BytesIO(download()), read_only=True, data_only=True)
    groups = defaultdict(set)
    try:
        for sheet in sorted({r["source_sheet"] for r in records}):
            rows = list(wb[sheet].iter_rows(values_only=True))
            from wa_math_k12 import locate_header, ALIASES
            _, cols = locate_header(rows, ALIASES)
            for r in (r for r in records if r["source_sheet"] == sheet):
                text = clean(rows[r["source_row"]-1][cols["statement"]])
                if hashlib.sha256(text.encode()).hexdigest() != r["statement_sha256"]:
                    raise ValueError("XLSX statement hash mismatch")
                groups[r["external_id"]].add(text)
    finally:
        wb.close()
    return {code: next(iter(texts)) for code,texts in groups.items()
            if len(texts)==1 and next(iter(texts))}


def load_ccss_texts(case_rows):
    wanted = {r["id"]: r for r in case_rows}
    texts = {}
    def consume(node):
        ident = node["identifier"]
        if ident not in wanted:
            return
        p = node["properties"]
        if not rights(p):
            raise ValueError("Unexpected CCSS item rights")
        text = str(p.get("description") or "").strip()
        if not text or hashlib.sha256(text.encode()).hexdigest() != wanted[ident]["description_sha256"]:
            raise ValueError("CCSS description hash mismatch")
        if ident in texts:
            raise ValueError("Duplicate CCSS text")
        texts[ident] = text
    stream(URL, consume, 512*1024*1024, NODES_SHA)
    if set(texts) != set(wanted):
        raise ValueError("Missing CCSS reference text")
    return texts


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--xlsx", type=Path, required=True)
    p.add_argument("--crosswalk", type=Path, required=True)
    p.add_argument("--case", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    records = read_verified(args.xlsx, XLSX_EXPORT_SHA)
    mappings = read_verified(args.crosswalk, CROSS_SHA)
    case = read_verified(args.case, CASE_EXPORT_SHA)
    case_rows = [r for r in case if r["framework_id"] == CCSS_ROOT
                 and r["normalized_type"] == "Standard" and r["description_sha256"]]
    queries = load_wa_texts(records)
    corpus = load_ccss_texts(case_rows)
    rankings = lexical_rank(corpus, queries)
    reference, excluded = make_reference(mappings, queries, case_rows)
    metrics, examples = evaluate(rankings, reference)
    summary = {"model": "tfidf_unigram_bigram_cosine_v1",
               "wa_query_codes": len(queries), "ccss_candidate_nodes": len(corpus),
               "publisher_crosswalk_rows": len(mappings), "reference_query_codes": len(reference),
               "excluded_reference_rows_by_reason": excluded,
               "eligible_reference_rows": len(mappings)-sum(excluded.values()),
               "metrics": metrics, "crosswalk_used_in_ranking": False,
               "statement_text_exported": False, "semantic_equivalence_verified": False,
               "note": "Positive-reference retrieval metrics only. Unlisted predictions are not proven negatives. No independent semantic labels."}
    args.output.mkdir(parents=True, exist_ok=True)
    files = {"summary.json": summary, "evaluation.json": examples,
             "ranked_candidates.json": [{"wa_code": code, "candidates":
                 [{"case_id": ident, "score": score} for ident,score in ranked]}
                 for code,ranked in sorted(rankings.items())]}
    for name, obj in files.items():
        (args.output/name).write_bytes((json.dumps(obj, indent=2, sort_keys=True)+"\n").encode())
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
