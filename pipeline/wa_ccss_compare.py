"""Compare fixed lexical retrieval methods on the existing WA/CCSS benchmark.

All methods share the identical corpus, queries and positive-reference set.
Parameters are fixed before evaluation; no publisher crosswalk enters ranking.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path

from wa_ccss_lexical import (
    CROSS_SHA, CCSS_ROOT, KS, CASE_EXPORT_SHA, XLSX_EXPORT_SHA,
    evaluate, features, lexical_rank, load_ccss_texts, load_wa_texts,
    make_reference, read_verified,
)

K1 = 1.2
B = 0.75
RRF_K = 60
BASELINE = {"hit_at_1": 0.859649, "hit_at_5": 0.97807,
            "hit_at_10": 0.995614, "rr_at_10": 0.904584}


def bm25_rank(corpus, queries, k1=K1, b=B):
    if not corpus or k1 <= 0 or not 0 <= b <= 1:
        raise ValueError("Invalid corpus or BM25 parameters")
    counts = {ident: features(text) for ident, text in sorted(corpus.items())}
    lengths = {ident: sum(bag.values()) for ident, bag in counts.items()}
    average = sum(lengths.values()) / len(counts)
    if not average:
        raise ValueError("Empty corpus features")
    df = Counter(t for bag in counts.values() for t in bag)
    idf = {t: math.log1p((len(counts) - n + 0.5) / (n + 0.5))
           for t, n in df.items()}
    result = {}
    for q, text in sorted(queries.items()):
        terms = sorted(features(text))
        scores = []
        for ident, bag in counts.items():
            norm = k1 * (1 - b + b * lengths[ident] / average)
            score = sum(idf[t] * bag[t] * (k1 + 1) / (bag[t] + norm)
                        for t in terms if bag[t] and t in idf)
            if score > 0:
                scores.append((ident, round(score, 12)))
        result[q] = sorted(scores, key=lambda pair: (-pair[1], pair[0]))[:max(KS)]
    return result


def fuse(first, second):
    if set(first) != set(second):
        raise ValueError("Ranking query sets differ")
    out = {}
    for code in sorted(first):
        scores = Counter()
        for ranking in (first[code], second[code]):
            for rank, (ident, _) in enumerate(ranking, 1):
                scores[ident] += 1 / (RRF_K + rank)
        out[code] = sorted(((i, round(s, 12)) for i,s in scores.items()),
                           key=lambda pair: (-pair[1], pair[0]))[:max(KS)]
    return out


def paired_hits(baseline, candidate, reference, k):
    counts = Counter({"both_hit": 0, "baseline_only": 0,
                      "candidate_only": 0, "neither_hit": 0})
    for code, gold in sorted(reference.items()):
        a = bool(set(i for i, _ in baseline[code][:k]) & gold)
        b = bool(set(i for i, _ in candidate[code][:k]) & gold)
        counts[("both_hit" if b else "baseline_only") if a
               else ("candidate_only" if b else "neither_hit")] += 1
    return dict(counts)


def compare(corpus, queries, reference):
    baseline = lexical_rank(corpus, queries)
    bm25 = bm25_rank(corpus, queries)
    methods = {"tfidf": baseline, "bm25": bm25, "rrf_top10": fuse(baseline, bm25)}
    metrics, rows = {}, {}
    for method, ranking in methods.items():
        metrics[method], rows[method] = evaluate(ranking, reference)
    paired = {method: {f"hit_at_{k}": paired_hits(baseline, ranking, reference, k)
                       for k in KS}
              for method, ranking in methods.items() if method != "tfidf"}
    return metrics, paired, rows, methods


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("xlsx", "crosswalk", "case", "output"):
        parser.add_argument("--" + arg, type=Path, required=True)
    a = parser.parse_args()
    records = read_verified(a.xlsx, XLSX_EXPORT_SHA)
    mappings = read_verified(a.crosswalk, CROSS_SHA)
    case = read_verified(a.case, CASE_EXPORT_SHA)
    case_rows = [r for r in case if r["framework_id"] == CCSS_ROOT
                 and r["normalized_type"] == "Standard" and r["description_sha256"]]
    queries = load_wa_texts(records)
    corpus = load_ccss_texts(case_rows)
    reference, excluded = make_reference(mappings, queries, case_rows)
    if (len(queries), len(corpus), len(reference)) != (402, 597, 228):
        raise ValueError("Benchmark population changed")
    metrics, paired, rows, rankings = compare(corpus, queries, reference)
    if any(metrics["tfidf"][k] != v for k, v in BASELINE.items()):
        raise ValueError("TF-IDF baseline regression")
    summary = {"status": "passed", "query_count": len(queries),
               "corpus_count": len(corpus), "reference_query_count": len(reference),
               "excluded_reference_rows_by_reason": excluded,
               "parameters": {"bm25_k1": K1, "bm25_b": B,
                              "rrf_k": RRF_K, "rrf_input_depth": max(KS)},
               "metrics": metrics, "paired_hits_vs_tfidf": paired,
               "crosswalk_used_in_ranking": False, "statement_text_exported": False,
               "semantic_equivalence_verified": False,
               "note": "Exploratory comparison on selected publisher positives; not an independent held-out test or precision estimate."}
    files = {"evaluation.json": rows, "ranked_candidates.json": rankings}
    a.output.mkdir(parents=True, exist_ok=True)
    summary["file_sha256"] = {}
    for name, data in files.items():
        payload = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()
        (a.output/name).write_bytes(payload)
        summary["file_sha256"][name] = hashlib.sha256(payload).hexdigest()
    (a.output/"summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
