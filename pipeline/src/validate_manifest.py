"""Offline release manifest verification. No inference or source downloads."""
import argparse
import ast
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

ROOT=Path(__file__).resolve().parents[2]
MANIFEST="data/manifest.json"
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

def resolve_path(m,value):
    safe_path(value)
    for r in m["generated"]+m["evidence_objects"]:
        if value in (r["path"],r.get("original_path")):
            return r["path"]
    raise ValueError("unknown_evidence_path:"+value)

def literal(data,name):
    for node in ast.parse(data).body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id==name for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError("missing_pin:"+name)

def shape(m):
    require(m["schema"]=="yggdrasil-knowledge-release-manifest-v2"
            and m["release"]=="v0.1" and m["status"]=="release_candidate","manifest_version")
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
        directory={"frameworks":"data/normalized/learning-commons",
                   "matching":"data/candidates/wa-va-math",
                   "review":"data/reviews/wa-va-math"}[r["stage"]]
        require(safe_path(r["path"])==directory+"/"+r["file"],"generated_path")
        require(r["storage"]=="git_versioned","storage_status")
        seen.add(r["id"])
    paths={r["path"] for r in m["generated"]}
    original={r["original_path"] for r in m["generated"]}
    require(len(original)==len(m["generated"]),"duplicate_original_path")
    for o in m["evidence_objects"]:
        path=safe_path(o["path"])
        require(path.startswith("data/") and path not in paths and
                HEX.fullmatch(o["git_blob_sha256"]),"evidence_pin")
        paths.add(path)
        if "original_path" in o:
            old=safe_path(o["original_path"])
            require(old not in original,"duplicate_original_path")
            original.add(old)
    for path in [m["rights"]["record"],m["inference"]["snapshot"],m["inference"]["prior"],
                 m["inference"]["protocol_path"],m["scientific_review"]["path"]]:
        require(path in paths,"missing_evidence_pin")
    code_paths={o["path"] for o in m["implementation"]}
    require(code_paths=={"pipeline/src/"+n+".py" for n in
            ("common","sources","matching","review","validate_manifest","validate_data")}
            and len(m["implementation"])==6,"implementation_set")
    for o in m["implementation"]:
        require(safe_path(o["path"]).startswith("pipeline/src/") and
                HEX.fullmatch(o["git_blob_sha256"]),"implementation_pin")
    for s in m["stages"].values():
        require(s["entrypoint"] in code_paths,"missing_generator_pin")

def verify(root,m,*,read_file=None,generated_root=None):
    shape(m)
    read_file=read_file or (lambda path:(root/path).read_bytes())
    evidence={}
    for o in m["evidence_objects"]:
        data=read_file(o["path"])
        require(blob_sha(data)==o["git_blob_sha256"],"evidence_blob_mismatch:"+o["path"])
        evidence[o["path"]]=data
    implementation={}
    for o in m["implementation"]:
        data=read_file(o["path"])
        require(blob_sha(data)==o["git_blob_sha256"],"implementation_blob_mismatch:"+o["path"])
        implementation[o["path"]]=data
    src={s["id"]:s for s in m["sources"]}
    nodes=src["lc-nodes"]
    rel=src["lc-relationships"]
    url="https://cdn.learningcommons.org/knowledge-graph/"+nodes["release"]+"/exports/nodes.jsonl?ref=docs_curl"
    require(nodes["url"]==url and rel["url"]==url.replace("/nodes.jsonl","/relationships.jsonl"),"source_url")
    require(literal(implementation["pipeline/src/common.py"],"RELEASE")==nodes["release"],"source_release")
    framework=implementation["pipeline/src/sources.py"]
    require(literal(framework,"NODES_SHA")==nodes["sha256"] and literal(framework,"REL_SHA")==rel["sha256"],"source_digest")
    expected={r["id"]:r["sha256"] for r in m["generated"]}
    packet=implementation["pipeline/src/review.py"]
    pins={**literal(packet,"FROZEN"),
          "hierarchy_edges.json":literal(packet,"EDGE_SHA"),
          "framework_nodes.json":literal(implementation["pipeline/src/common.py"],"CASE_EXPORT_SHA"),
          "primary_tasks.json":json.loads(evidence[m["inference"]["protocol_path"]])["primary_tasks_sha256"]}
    require(expected==pins,"generated_pin_mismatch")
    rights=json.loads(evidence[m["rights"]["record"]])
    require(rights["nodes_sha256"]==nodes["sha256"] and rights["source_url"]==nodes["url"]
            and rights["release"]==nodes["release"] and rights["primary_tasks_sha256"]==expected["primary_tasks.json"]
            and rights["decision"]=="approved_bounded_four_pair_pilot"
            and rights["activation"]["max_attempts"]==4,"rights_binding")
    inf=m["inference"]
    protocol=json.loads(evidence[inf["protocol_path"]])
    require(protocol["schema"]=="yggdrasil-inference-protocol-v1" and protocol["protocol"]==inf["protocol"]
            and protocol["provider"]==inf["provider"] and protocol["model"]==inf["model"]
            and protocol["source_sha256"]==nodes["sha256"] and protocol["primary_tasks_sha256"]==expected["primary_tasks.json"]
            and protocol["limits"]["new_calls_authorized"] is False and bool(protocol["system_instructions"]),"protocol_binding")
    snap=json.loads(evidence[inf["snapshot"]])
    prior=json.loads(evidence[inf["prior"]])
    require(snap["source"]["nodes_sha256"]==prior["source_sha256"]==nodes["sha256"]
            and snap["source"]["primary_tasks_sha256"]==prior["primary_tasks_sha256"]==expected["primary_tasks.json"],
            "review_source_binding")
    require(snap["lineage"]["workflow_run"]==inf["workflow_run"]
            and snap["lineage"]["activation_commit"]==inf["activation_commit"]
            and snap["lineage"]["prior_git_blob"]==blob_sha(evidence[inf["prior"]])
            and resolve_path(m,snap["lineage"]["prior_path"])==inf["prior"] and resolve_path(m,snap["lineage"]["rights_path"])==m["rights"]["record"],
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
                and i["model"]==inf["model"]==protocol["model"]
                and i["protocol"]==inf["protocol"]
                and HEX.fullmatch(i["source_sha256"]) and HEX.fullmatch(i["request_sha256"])
                and i["request_sha256"]==r["request_sha256"],"attempt_identity")
        require(v["source_sha256"]==nodes["sha256"] and v["source_url"]==nodes["url"]
                and v["primary_tasks_sha256"]==expected["primary_tasks.json"]
                and v["review_status"]=="ai_provisional_api" and bool(v["change_notice"]),"result_provenance")
        schema=protocol["response_format"]["json_schema"]["schema"]
        require(set(d)==set(schema["required"]) and d["relation"] in schema["properties"]["relation"]["enum"]
                and d["grade_comparison"] in schema["properties"]["grade_comparison"]["enum"]
                and isinstance(d["rationale"],str) and all(isinstance(d[k],list) and all(isinstance(x,str) for x in d[k])
                    for k in ("wa_components","va_components","evidence_ids")),"response_schema_binding")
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
              else root/r["path"])
        if generated_root is not None or r["storage"]=="git_versioned":
            require(sha(path.read_bytes())==r["sha256"],"generated_bytes_mismatch:"+r["id"])
            checked+=1
    return {"release":m["release"],"sources_pinned":len(src),
            "generated_digests_pinned":len(expected),"generated_files_verified":checked,
            "evidence_files_verified":len(evidence),"implementation_files_verified":len(implementation),"git_history_required":False,"provisional_reviews_verified":len(attempts),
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
