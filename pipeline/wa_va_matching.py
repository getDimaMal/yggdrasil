"""Exploratory bidirectional WA-2026 / VA-2023 candidate retrieval.

The two frameworks have different granularity. Neither low similarity nor a
missing reciprocal match is evidence of a curricular gap. No text is exported.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
import re
import unicodedata
from pathlib import Path
from release_common import read_verified, CASE_EXPORT_SHA
from learning_commons_frameworks import stream, URL, NODES_SHA, rights

WA = "891e4b6c-bcad-5e26-874d-211b247fa3b4"
VA = "99fe6155-0533-5f65-bba7-dda76ad3fb7a"
SAMPLE_PER_STRATUM = 12
DEPTH = 10


KS = (1, 5, 10)
TOKEN = re.compile(r"\d+(?:\.\d+)?|[^\W\d_]+|[+−×÷=<>≤≥^/%]", re.UNICODE)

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

def load_selected_texts(case_rows):
    wanted = {r["id"]: r for r in case_rows}
    texts = {}
    def consume(node):
        ident = node["identifier"]
        if ident not in wanted:
            return
        p = node["properties"]
        if not rights(p):
            raise ValueError("Unexpected selected standard item rights")
        text = str(p.get("description") or "").strip()
        if not text or hashlib.sha256(text.encode()).hexdigest() != wanted[ident]["description_sha256"]:
            raise ValueError("selected standard description hash mismatch")
        if ident in texts:
            raise ValueError("Duplicate selected standard text")
        texts[ident] = text
    stream(URL, consume, 512*1024*1024, NODES_SHA)
    if set(texts) != set(wanted):
        raise ValueError("Missing selected standard reference text")
    return texts


def grade_evidence(a, b):
    # Compare only explicit grade labels, without guessing course equivalences.
    x = {s.strip().casefold() for s in a.split(";") if s.strip()}
    y = {s.strip().casefold() for s in b.split(";") if s.strip()}
    return "unknown" if not x or not y else "overlap" if x & y else "disjoint_labels"


def summarize_direction(source, target, forward, reverse):
    if set(source) != set(forward) or set(target) != set(reverse):
        raise ValueError("Ranking population mismatch")
    reverse_positions = {q: {i: k for k,(i,_) in enumerate(r,1)}
                         for q,r in reverse.items()}
    pairs, queues = [], []
    for ident in sorted(source):
        candidates = []
        for rank,(other,score) in enumerate(forward[ident],1):
            a,b = source[ident],target[other]
            candidates.append({"target_id":other,"rank":rank,"score":score,
                "reverse_rank_at_10":reverse_positions[other].get(ident),
                "exact_statement_hash":bool(a["description_sha256"] and
                    a["description_sha256"] == b["description_sha256"]),
                "grade_evidence":grade_evidence(a["grades"],b["grades"])})
        top = candidates[0] if candidates else None
        if not top:
            stratum = "no_positive_lexical_score"
        elif top["exact_statement_hash"]:
            stratum = "identical_text_top1"
        elif top["score"] < 0.2:
            stratum = "low_score_top1"
        elif top["reverse_rank_at_10"] == 1:
            stratum = "reciprocal_top1"
        elif top["reverse_rank_at_10"] is not None:
            stratum = "reciprocal_top10"
        else:
            stratum = "nonreciprocal_top1"
        # These are audit strata, not confidence probabilities or gap labels.
        queues.append({"source_id":ident, "source_code":source[ident]["statement_code"],
                       "source_grades":source[ident]["grades"], "stratum":stratum,
                       "top_candidate":top,"status":"unreviewed"})
        pairs.append({"source_id":ident,"candidates":candidates})
    counts = Counter(r["stratum"] for r in queues)
    samples = []
    for stratum in sorted(counts):
        eligible = [r for r in queues if r["stratum"] == stratum]
        eligible.sort(key=lambda r: hashlib.sha256(
            ("yggdrasil-wa-va-audit-v1:"+r["source_id"]).encode()).hexdigest())
        samples.extend(eligible[:SAMPLE_PER_STRATUM])
    summary = {"source_nodes":len(source), "target_nodes":len(target),
               "audit_strata":dict(sorted(counts.items())),
               "top_candidate_grade_evidence":dict(sorted(Counter(
                   r["top_candidate"]["grade_evidence"] if r["top_candidate"] else "no_candidate"
                   for r in queues).items())),
               "sample_count":len(samples),
               "sample_per_stratum_max":SAMPLE_PER_STRATUM,
               "candidate_edges":sum(len(r["candidates"]) for r in pairs)}
    return summary,pairs,queues,samples


def compare(wa,va,wa_texts,va_texts):
    if set(wa)!=set(wa_texts) or set(va)!=set(va_texts):
        raise ValueError("Missing statement text")
    if not wa or not va or set(wa)&set(va):
        raise ValueError("Invalid framework populations")
    forward=lexical_rank(va_texts,wa_texts)
    reverse=lexical_rank(wa_texts,va_texts)
    result={}
    summary={"algorithm":"tfidf_unigram_bigram_cosine_v1","top_k":DEPTH,
             "low_score_stratum_threshold":0.2,
             "threshold_calibrated":False,"semantic_equivalence_verified":False,
             "independent_reference_available":False,"gaps_confirmed":0,
             "main_graph_modified":False,"statement_text_exported":False,
             "directions":{}}
    for key,a,b,f,r in (("wa_to_va",wa,va,forward,reverse),
                        ("va_to_wa",va,wa,reverse,forward)):
        stats,pairs,queue,sample=summarize_direction(a,b,f,r)
        summary["directions"][key]=stats
        result[key+"_candidates.json"]=pairs
        result[key+"_review_queue.json"]=queue
        result[key+"_audit_sample.json"]=sample
    result["summary.json"]=summary
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    case=read_verified(a.case,CASE_EXPORT_SHA)
    selected=[r for r in case if r["framework_id"] in (WA,VA)
              and r["normalized_type"]=="Standard" and r["description_sha256"]]
    wa={r["id"]:r for r in selected if r["framework_id"]==WA}
    va={r["id"]:r for r in selected if r["framework_id"]==VA}
    if (len(wa),len(va))!=(1057,1654) or len(selected)!=len(wa)+len(va):
        raise ValueError("Framework population changed")
    # The existing loader verifies item rights, hashes and pinned source bytes.
    texts=load_selected_texts(selected)
    result=compare(wa,va,{i:texts[i] for i in wa},{i:texts[i] for i in va})
    a.output.mkdir(parents=True,exist_ok=True)
    hashes={}
    for name,obj in sorted(result.items()):
        if name=="summary.json":
            continue
        data=(json.dumps(obj,indent=2,sort_keys=True)+"\n").encode()
        (a.output/name).write_bytes(data)
        hashes[name]=hashlib.sha256(data).hexdigest()
    result["summary.json"]["file_sha256"]=hashes
    data=json.dumps(result["summary.json"],indent=2,sort_keys=True)+"\n"
    (a.output/"summary.json").write_text(data,encoding="utf-8")
    print(data)


if __name__=="__main__":
    main()
