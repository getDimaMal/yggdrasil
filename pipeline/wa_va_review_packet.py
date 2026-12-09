"""Prepare blinded expert review tasks from frozen WA/VA retrieval artifacts.

No new labels are inferred. The reviewer-facing packet omits ranking scores
and strata; the separate manifest restores sampling context after annotation.
Source text stays in the original sources, referenced by CASE URI and UUID.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

from knowledge_models import serialize_table
from wa_reconcile import read_verified, CASE_EXPORT_SHA
from wa_va_matching import WA, VA

EDGE_SHA = "8871bccb41e415881db9d3cebc53e77459a77d5e6f648bb823bea8d68352a8c7"
FROZEN = {
    "wa_to_va_audit_sample.json": "7126dbd921dbd018963b0fc32fc7574058ff41c44039c6d8de6be7357d0f9b3e",
    "va_to_wa_audit_sample.json": "2d7102c2db45776e42518c70101b094bbfbc955cca12fb909ec6171c32d53db3",
    "wa_to_va_candidates.json": "8c340400cc4465bc54283317d68f25005d90d01f381c4be922382b1784607d41",
    "va_to_wa_candidates.json": "c8f1e680a83793ad454942c1a8c62f836a002931215f943464a30a555b519ee8",
}
LABELS = ["equivalent", "wa_broader", "wa_narrower", "partial_overlap",
          "related_not_overlapping", "unrelated", "insufficient_evidence"]
DECISION_FIELDS = ("task_id", "relation", "grade_comparison", "rationale",
                   "evidence_refs", "reviewer", "reviewed_at")
RULES = {
    "equivalent": "Both requirements entail the same substantive knowledge or performance.",
    "wa_broader": "Washington entails Virginia, but the converse does not hold.",
    "wa_narrower": "Virginia entails Washington, but the converse does not hold.",
    "partial_overlap": "Shared substantive content, neither entails the other.",
    "related_not_overlapping": "Related subject but no shared required content or performance.",
    "unrelated": "No substantive relationship.",
    "insufficient_evidence": "Cannot decide from verified source statements and context.",
}
GRADE_LABELS = ["same_or_overlapping", "different", "not_comparable", "unknown"]


def descriptor(node):
    return {key: node.get(key, "") for key in (
        "id", "framework_id", "framework_key", "case_uuid", "case_uri",
        "statement_code", "alternate_code", "normalized_type", "grades",
        "description_sha256", "source_version", "license", "attribution")}


def index_hierarchy(nodes, edges):
    parents = defaultdict(set)
    for edge in edges:
        a, b = edge["source_id"], edge["target_id"]
        if a not in nodes or b not in nodes:
            raise ValueError("Dangling hierarchy endpoint")
        if nodes[a]["framework_id"] != nodes[b]["framework_id"]:
            raise ValueError("Cross-framework hierarchy edge")
        parents[b].add(a)
    return parents


def context(ident, nodes, parents):
    visited, frontier, result = {ident}, {ident}, []
    while frontier:
        next_ids = set().union(*(parents[i] for i in frontier)) - visited
        if not next_ids:
            break
        result.append([descriptor(nodes[i]) for i in sorted(next_ids)])
        visited.update(next_ids)
        frontier = next_ids
    return {"node": descriptor(nodes[ident]), "ancestors_by_distance": result}


def task_id(wa, va):
    return "wa-va-v1:" + hashlib.sha256((wa + ":" + va).encode()).hexdigest()


def prepare(case, edges, data):
    nodes = {r["id"]: r for r in case}
    if len(nodes) != len(case):
        raise ValueError("Duplicate node")
    parents = index_hierarchy(nodes, edges)
    tasks, evidence, queries = {}, defaultdict(list), []
    for direction, source_root, target_root in (
            ("wa_to_va", WA, VA), ("va_to_wa", VA, WA)):
        samples = data[direction+"_audit_sample.json"]
        candidate_rows = data[direction+"_candidates.json"]
        by_source = {r["source_id"]: r["candidates"] for r in candidate_rows}
        if len(by_source) != len(candidate_rows):
            raise ValueError("Duplicate candidate query")
        if len({r["source_id"] for r in samples}) != len(samples):
            raise ValueError("Duplicate sampled query")
        for s in samples:
            source = s["source_id"]
            if nodes[source]["framework_id"] != source_root:
                raise ValueError("Sample source belongs to wrong framework")
            candidates = by_source[source]
            if (candidates[0] if candidates else None) != s["top_candidate"]:
                raise ValueError("Frozen top candidate mismatch")
            refs = []
            for c in candidates:
                target = c["target_id"]
                if nodes[target]["framework_id"] != target_root:
                    raise ValueError("Candidate belongs to wrong framework")
                wa, va = (source,target) if direction == "wa_to_va" else (target,source)
                ident = task_id(wa,va)
                refs.append(ident)
                tasks.setdefault(ident, {"task_id": ident,
                    "washington": context(wa,nodes,parents),
                    "virginia": context(va,nodes,parents)})
                evidence[ident].append({"direction":direction,"source_id":source,
                    "stratum":s["stratum"], **c})
            queries.append({"source_id":source, "direction":direction,
                            "stratum":s["stratum"], "ranked_task_ids":refs,
                            "top1_task_id":refs[0] if refs else None})
    primary_ids = {q["top1_task_id"] for q in queries if q["top1_task_id"]}
    primary = [tasks[i] for i in sorted(primary_ids)]
    secondary = [tasks[i] for i in sorted(set(tasks)-primary_ids)]
    decisions = [dict.fromkeys(DECISION_FIELDS,"") for _ in primary]
    for decision, task in zip(decisions, primary):
        decision["task_id"] = task["task_id"]
    summary = {"sampled_queries":len(queries), "primary_unique_pairs":len(primary),
               "secondary_unique_pairs":len(secondary), "all_unique_pairs":len(tasks),
               "queries_without_candidate":sum(not q["ranked_task_ids"] for q in queries),
               "sampled_queries_by_direction":dict(Counter(q["direction"] for q in queries)),
               "labeled_pairs":0, "statement_text_exported":False,
               "rank_and_stratum_hidden_in_primary_packet":True,
               "semantic_equivalence_verified":False,"main_graph_modified":False}
    manifest = {"queries":queries,"task_evidence":dict(sorted(evidence.items())),
                "note":"Keep hidden during first-pass annotation; rank is not evidence of equivalence."}
    protocol = {"version":"wa-va-review-v1","relation_labels":RULES,
        "grade_labels":GRADE_LABELS,
        "instructions":[
            "Read both original statements and ancestor context; verify their identifiers and editions.",
            "Classify required knowledge and performance separately from grade placement.",
            "Use the WA-relative direction in broader/narrower labels.",
            "Record a short original rationale and source references; do not copy source statements.",
            "If sources cannot be accessed, use insufficient_evidence.",
            "Do not infer missing curriculum content from a nonmatching pair or a top-10 list.",
            "Do not modify the canonical graph. Review one or more secondary candidates when necessary."
        ],
        "sampling_note":"Equal-sized strata are not a representative random sample; do not report unweighted population accuracy."}
    files = {"primary_tasks.json":primary,"secondary_tasks.json":secondary,
             "sampling_manifest.json":manifest,"annotation_protocol.json":protocol,
             "summary.json":summary}
    result = {n:json.dumps(v,indent=2,sort_keys=True)+"\n" for n,v in files.items()}
    result.update(serialize_table("primary_decisions",decisions,DECISION_FIELDS))
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("case","edges","matching","output"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    case=read_verified(a.case,CASE_EXPORT_SHA)
    edges=read_verified(a.edges,EDGE_SHA)
    data={name:read_verified(a.matching/name,digest) for name,digest in FROZEN.items()}
    files=prepare(case,edges,data)
    if files != prepare(case,edges,data):
        raise ValueError("Non-deterministic review packet")
    summary=json.loads(files["summary.json"])
    if summary["sampled_queries"] != 96:
        raise ValueError("Unexpected sample size")
    a.output.mkdir(parents=True,exist_ok=True)
    for name,value in files.items():
        (a.output/name).write_bytes(value.encode())
    print(files["summary.json"])


if __name__=="__main__":
    main()
