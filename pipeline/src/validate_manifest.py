"""Offline release manifest verification. No inference or source downloads."""
import argparse
import ast
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

from data_paths import path_index, resolve_data_path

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
        directory={"frameworks":"data/sources/learning-commons/v1.17.0/normalized",
                   "matching":"data/studies/wa-va-math/candidates/v1",
                   "review":"data/studies/wa-va-math/candidates/v1"}[r["stage"]]
        require(safe_path(r["path"])==directory+"/"+r["file"].replace("_","-"),"generated_path")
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
    required_evidence = {m["rights"]["record"]: "rights_evidence",
                         m["scientific_protocol"]["path"]: "inference_protocol"}
    require(len(required_evidence)==2 and
            {o["path"]: o["role"] for o in m["evidence_objects"]}==required_evidence,
            "evidence_set")
    require(m["scientific_protocol"]["execution_authorized"] is False
            and m["operational_scope"]["live_inference"] is False,"execution_not_authorized")
    code_paths={o["path"] for o in m["implementation"]}
    require(code_paths=={"pipeline/src/"+n+".py" for n in
            ("common","sources","matching","review","validate_manifest","validate_data","data_paths")}
            and len(m["implementation"])==7,"implementation_set")
    for o in m["implementation"]:
        require(safe_path(o["path"]).startswith("pipeline/src/") and
                HEX.fullmatch(o["git_blob_sha256"]),"implementation_pin")
    for s in m["stages"].values():
        require(s["entrypoint"] in code_paths,"missing_generator_pin")
    path_index(m)

def verify(root,m,*,read_file=None,generated_root=None):
    shape(m)
    index=path_index(m)
    read_file=read_file or (lambda path: (resolve_data_path(root,path,index=index)
        if path.startswith("data/") else root/path).read_bytes())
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
    rights=json.loads(evidence[m["rights"]["record"]])
    pins={**literal(packet,"FROZEN"),
          "hierarchy_edges.json":literal(packet,"EDGE_SHA"),
          "framework_nodes.json":literal(implementation["pipeline/src/common.py"],"CASE_EXPORT_SHA"),
          "primary_tasks.json":rights["primary_tasks_sha256"]}
    require(expected==pins,"generated_pin_mismatch")
    # Retain source provenance and methodology, never a trial execution grant.
    require(rights["nodes_sha256"]==nodes["sha256"] and rights["source_url"]==nodes["url"]
            and rights["release"]==nodes["release"] and rights["primary_tasks_sha256"]==expected["primary_tasks.json"]
            and rights["schema"]=="source-rights-v1"
            and rights["execution_authorized"] is False
            and rights["decision"]=="source_rights_evidence_only"
            and set(rights)=={"schema","reviewed_at","dataset","release","source_url",
                "nodes_sha256","primary_tasks_sha256","evidence","dataset_catalog",
                "permissions","decision","note","execution_authorized"},"rights_binding")
    protocol=json.loads(evidence[m["scientific_protocol"]["path"]])
    schema=protocol["response_format"]["json_schema"]["schema"]
    require(set(protocol)=={"schema","version","protocol_id","system_instructions","response_format","payload"}
            and protocol["schema"]=="scientific-protocol" and type(protocol["version"]) is int
            and protocol["version"]==1 and protocol["protocol_id"]==m["scientific_protocol"]["protocol_id"]
            and bool(protocol["system_instructions"].strip())
            and set(schema["properties"]["relation"]["enum"])==set(literal(packet,"LABELS"))
            and set(schema["properties"]["grade_comparison"]["enum"])==set(literal(packet,"GRADE_LABELS")),
            "protocol_binding")
    checked=0
    for r in m["generated"]:
        path=(generated_root/r["stage"]/r["file"] if generated_root is not None
              else resolve_data_path(root,r["path"],index=index))
        if generated_root is not None or r["storage"]=="git_versioned":
            require(sha(path.read_bytes())==r["sha256"],"generated_bytes_mismatch:"+r["id"])
            checked+=1
    return {"release":m["release"],"sources_pinned":len(src),
            "generated_digests_pinned":len(expected),"generated_files_verified":checked,
            "evidence_files_verified":len(evidence),"implementation_files_verified":len(implementation),
            "git_history_required":False,"accepted_labels":0,"api_calls":0,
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
