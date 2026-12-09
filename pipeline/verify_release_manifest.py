"""Offline release manifest verification. No inference or source downloads."""
import argparse
import ast
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess

ROOT=Path(__file__).resolve().parent.parent
MANIFEST="pipeline/releases/v0.1/manifest.json"
HEX=re.compile(r"[0-9a-f]{64}")
EXPECTED_FILES={
    "framework_nodes.json","hierarchy_edges.json",
    "wa_to_va_candidates.json","va_to_wa_candidates.json",
    "wa_to_va_audit_sample.json","va_to_wa_audit_sample.json","primary_tasks.json",
}
CREDIT_LICENSE="https://creativecommons.org/licenses/by/4.0/"

def require(condition,code):
    if not condition:
        raise ValueError(code)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def blob_sha(data):
    return sha(("blob "+str(len(data))+"\0").encode()+data)

def digest(obj):
    return sha(json.dumps(obj,sort_keys=True,separators=(",",":"),
                         ensure_ascii=False,allow_nan=False).encode())

def safe_path(value):
    p=PurePosixPath(value)
    require(not p.is_absolute() and ".." not in p.parts and str(p)==value,
            "unsafe_manifest_path")
    return value

def git(root,*args):
    return subprocess.check_output(["git","-C",str(root),*args],stderr=subprocess.PIPE)

def literal(data,name):
    for node in ast.parse(data).body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id==name for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError("missing_pin:"+name)

def shape(m):
    require(m["schema"]=="yggdrasil-knowledge-release-manifest-v1"
            and m["release"]=="v0.1" and m["status"]=="release_candidate","manifest_version")
    require(bool(HEX.fullmatch(m["baseline_commit"])),"invalid_baseline")
    sources=m["sources"]
    require(len(sources)==2 and {s["id"] for s in sources}=={"lc-nodes","lc-relationships"},"source_set")
    seen={s["id"] for s in sources}
    for s in sources:
        require(s["layer"]=="L0" and s["release"]=="v1.17.0" and HEX.fullmatch(s["sha256"])
                and s["storage"]=="external_pinned_no_local_archive","source_pin")
    require(len(m["generated"])==len(EXPECTED_FILES),"generated_count")
    require({r["id"] for r in m["generated"]}==EXPECTED_FILES,"generated_set")
    for r in m["generated"]:
        require(r["layer"] in ("L1","L2") and r["id"] not in seen and r["file"]==r["id"]
                and r["stage"] in m["stages"] and bool(HEX.fullmatch(r["sha256"])),"generated_pin")
        require(bool(r["inputs"]) and set(r["inputs"])<=seen,"lineage_order")
        require(safe_path(r["planned_path"])=="pipeline/releases/v0.1/data/"+r["stage"]+"/"+r["file"],
                "generated_path")
        require(r["storage"] in ("rebuild_only_pending_R03","git_versioned"),"storage_status")
        seen.add(r["id"])
    paths=set()
    for o in m["repository_objects"]:
        path=safe_path(o["path"])
        require(path not in paths and o["commit"]==m["baseline_commit"]
                and HEX.fullmatch(o["git_blob_sha256"])
                and o["role"] in ("historical_ai_review","rights_evidence","historical_generator"),
                "repository_pin")
        paths.add(path)
    for path in [m["rights"]["record"],m["inference"]["snapshot"],m["inference"]["prior"]]:
        require(path in paths,"missing_repository_pin")
    for s in m["stages"].values():
        require(s["entrypoint"] in paths,"missing_generator_pin")

def verify(root,m,*,read_historical=None,generated_root=None):
    shape(m)
    if read_historical is None:
        require(git(root,"rev-parse","--show-object-format").decode().strip()=="sha256","git_format")
        read_historical=lambda o:git(root,"show",o["commit"]+":"+o["path"])
    historical={}
    for o in m["repository_objects"]:
        data=read_historical(o)
        require(blob_sha(data)==o["git_blob_sha256"],"historical_blob_mismatch:"+o["path"])
        historical[o["path"]]=data
        # Immutable scientific results and rights evidence must also be
        # present in the release checkout; historical generators may move.
        if o["role"]!="historical_generator":
            require((root/o["path"]).read_bytes()==data,"current_evidence_mismatch:"+o["path"])
    src={s["id"]:s for s in m["sources"]}
    nodes=src["lc-nodes"]
    rel=src["lc-relationships"]
    url="https://cdn.learningcommons.org/knowledge-graph/"+nodes["release"]+"/exports/nodes.jsonl?ref=docs_curl"
    require(nodes["url"]==url and rel["url"]==url.replace("/nodes.jsonl","/relationships.jsonl"),"source_url")
    require(literal(historical["pipeline/learning_commons_probe.py"],"RELEASE")==nodes["release"],"source_release")
    framework=historical["pipeline/learning_commons_frameworks.py"]
    require(literal(framework,"NODES_SHA")==nodes["sha256"] and literal(framework,"REL_SHA")==rel["sha256"],"source_digest")
    expected={r["id"]:r["sha256"] for r in m["generated"]}
    packet=historical["pipeline/wa_va_review_packet.py"]
    pins={**literal(packet,"FROZEN"),
          "hierarchy_edges.json":literal(packet,"EDGE_SHA"),
          "framework_nodes.json":literal(historical["pipeline/wa_reconcile.py"],"CASE_EXPORT_SHA"),
          "primary_tasks.json":literal(historical["pipeline/wa_va_verified_evidence.py"],"TASKS_SHA")}
    require(expected==pins,"generated_pin_mismatch")
    rights=json.loads(historical[m["rights"]["record"]])
    require(rights["nodes_sha256"]==nodes["sha256"] and rights["source_url"]==nodes["url"]
            and rights["release"]==nodes["release"] and rights["primary_tasks_sha256"]==expected["primary_tasks.json"]
            and rights["decision"]=="approved_bounded_four_pair_pilot"
            and rights["activation"]["max_attempts"]==4,"rights_binding")
    inf=m["inference"]
    snap=json.loads(historical[inf["snapshot"]])
    prior=json.loads(historical[inf["prior"]])
    require(snap["source"]["nodes_sha256"]==prior["source_sha256"]==nodes["sha256"]
            and snap["source"]["primary_tasks_sha256"]==prior["primary_tasks_sha256"]==expected["primary_tasks.json"],
            "review_source_binding")
    require(snap["lineage"]["workflow_run"]==inf["workflow_run"]
            and snap["lineage"]["activation_commit"]==inf["activation_commit"]
            and snap["lineage"]["prior_git_blob"]==blob_sha(historical[inf["prior"]])
            and snap["lineage"]["prior_path"]==inf["prior"] and snap["lineage"]["rights_path"]==m["rights"]["record"],
            "review_run_binding")
    refs={r["task_id"]:r for r in prior["decisions"]}
    comparisons={r["task_id"]:r for r in snap["comparisons"]}
    attempts=snap["attempts"]
    ids={r["task_id"] for r in attempts}
    require(len(attempts)==len(ids)==len(comparisons)==inf["pairs"]==4 and ids==set(comparisons) and ids<=set(refs),"review_pairs")
    relation_matches=grade_matches=tokens=0
    for r in attempts:
        tid=r["task_id"]
        i=r["identity"]
        v=r["result"]
        d=v["decision"]
        c=comparisons[tid]
        prev=refs[tid]
        require(r["state"]=="provisional" and i["task_id"]==tid and r["attempt_id"]==digest(i)
                and i["provider"]==r["provider"]==inf["provider"]
                and i["model"]==inf["model"]==literal(historical["pipeline/llm_providers.py"],"GROQ_MODEL")
                and i["protocol"]==inf["protocol"]
                and HEX.fullmatch(i["source_sha256"]) and HEX.fullmatch(i["request_sha256"])
                and i["request_sha256"]==r["request_sha256"],"attempt_identity")
        require(v["source_sha256"]==nodes["sha256"] and v["source_url"]==nodes["url"]
                and v["primary_tasks_sha256"]==expected["primary_tasks.json"]
                and v["review_status"]=="ai_provisional_api" and bool(v["change_notice"]),"result_provenance")
        credits=v["attribution"]
        require(bool(credits) and all(a["license"]==CREDIT_LICENSE and a["attribution"].strip()
                                       for a in credits)
                and set(d["evidence_ids"])<={a["id"] for a in credits},"attribution_binding")
        agree=d["relation"]==prev["proposed_relation"]
        grade=d["grade_comparison"]==prev["grade_comparison"]
        require(c["groq_relation"]==d["relation"] and c["prior_relation"]==prev["proposed_relation"]
                and c["groq_grade"]==d["grade_comparison"] and c["prior_grade"]==prev["grade_comparison"]
                and c["relation_agreement"] is agree and c["grade_agreement"] is grade
                and c["adjudication_status"]=="pending_independent_review","comparison_binding")
        u=v["usage"]
        require(r["actual_tokens"]==u["total_tokens"]==u["input_tokens"]+u["output_tokens"],"usage_binding")
        relation_matches+=agree
        grade_matches+=grade
        tokens+=r["actual_tokens"]
    require(relation_matches==snap["summary"]["relation_agreements"]==inf["relation_agreements"]
            and grade_matches==snap["summary"]["grade_agreements"]==inf["grade_agreements"]
            and tokens==snap["summary"]["actual_tokens"]==inf["total_tokens"]
            and snap["summary"]["accepted_labels"]==inf["accepted_labels"]==0
            and snap["summary"]["canonical_changes"]==0
            and snap["summary"]["independent_restore_verified"] is True,"summary_binding")
    checked=0
    for r in m["generated"]:
        path=(generated_root/r["stage"]/r["file"] if generated_root is not None
              else root/r["planned_path"])
        if generated_root is not None or r["storage"]=="git_versioned":
            require(sha(path.read_bytes())==r["sha256"],"generated_bytes_mismatch:"+r["id"])
            checked+=1
    return {"release":m["release"],"sources_pinned":len(src),
            "generated_digests_pinned":len(expected),"generated_files_verified":checked,
            "historical_blobs_verified":len(historical),"provisional_reviews_verified":len(attempts),
            "relation_agreements":relation_matches,"grade_agreements":grade_matches,
            "total_tokens":tokens,"accepted_labels":0,"api_calls":0,
            "raw_archive_present":False,"canonical_graph_modified":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=ROOT)
    p.add_argument("--generated-root",type=Path)
    a=p.parse_args()
    m=json.loads((a.root/MANIFEST).read_bytes())
    print(json.dumps(verify(a.root,m,generated_root=a.generated_root),sort_keys=True))

if __name__=="__main__":
    main()
