"""Validate the seven frozen metadata-only datasets without writes or inference."""
import json
from collections import Counter

from validate_manifest import ROOT, MANIFEST, require, sha, blob_sha
from data_paths import path_index, resolve_data_path
from sources import NODE_FIELDS, EDGE_FIELDS, ROOTS
from review import task_id, index_hierarchy, context
from matching import WA, VA

LICENSE="https://creativecommons.org/licenses/by/4.0/"
CANDIDATE_FIELDS={"target_id","rank","score","reverse_rank_at_10","exact_statement_hash","grade_evidence"}
SAMPLE_FIELDS={"source_id","source_code","source_grades","stratum","top_candidate","status"}
MAX_FILE=20*1024*1024
MAX_TOTAL=40*1024*1024

def credited(rows,fields):
    require(all(set(r)==set(fields) and r["license"]==LICENSE and
                isinstance(r["attribution"],str) and r["attribution"].strip()
                for r in rows),"metadata_or_license_invalid")

def validate_data(data):
    nodes=data["framework_nodes.json"]
    edges=data["hierarchy_edges.json"]
    credited(nodes,NODE_FIELDS)
    credited(edges,EDGE_FIELDS)
    by_id={r["id"]:r for r in nodes}
    require(len(nodes)==len(by_id)==4117 and len(edges)==4114 and
            len({e["id"] for e in edges})==len(edges),"graph_counts")
    require(all(r["framework_id"] in ROOTS and r["framework_key"]==ROOTS[r["framework_id"]]
                and r["source_version"]=="v1.17.0" for r in nodes),"framework_scope")
    require(all(e["relation"]=="hasChild" and e["source_id"] in by_id and
                e["target_id"] in by_id and e["framework_id"]==by_id[e["source_id"]]["framework_id"]
                ==by_id[e["target_id"]]["framework_id"] for e in edges),"edge_scope")
    parents=index_hierarchy(by_id,edges)
    count=0
    sampled=set()
    for direction,source,target,size in (("wa_to_va",WA,VA,1057),("va_to_wa",VA,WA,1654)):
        rows=data[direction+"_candidates.json"]
        lookup={r["source_id"]:r["candidates"] for r in rows}
        require(len(rows)==len(lookup)==size,"candidate_count")
        for r in rows:
            require(set(r)=={"source_id","candidates"} and
                    by_id[r["source_id"]]["framework_id"]==source,"candidate_source")
            candidates=r["candidates"]
            require(len(candidates)==10 and len({c["target_id"] for c in candidates})==10,"candidate_depth")
            for rank,c in enumerate(candidates,1):
                require(set(c)==CANDIDATE_FIELDS and c["rank"]==rank and
                        by_id[c["target_id"]]["framework_id"]==target and
                        isinstance(c["score"],(int,float)) and 0<=c["score"]<=1.000001,"candidate_fields")
            count+=len(candidates)
        samples=data[direction+"_audit_sample.json"]
        require(len(samples)==48 and len({r["source_id"] for r in samples})==48,"sample_count")
        for r in samples:
            require(set(r)==SAMPLE_FIELDS and r["status"]=="unreviewed" and
                    r["source_id"] in lookup and r["top_candidate"]==lookup[r["source_id"]][0] and
                    r["source_code"]==by_id[r["source_id"]]["statement_code"] and
                    r["source_grades"]==by_id[r["source_id"]]["grades"],"sample_binding")
            a,b=r["source_id"],r["top_candidate"]["target_id"]
            sampled.add(task_id(a,b) if direction=="wa_to_va" else task_id(b,a))
    tasks=data["primary_tasks.json"]
    require(count==27110 and len(tasks)==len(sampled)==96 and
            {t["task_id"] for t in tasks}==sampled,"task_population")
    for t in tasks:
        require(set(t)=={"task_id","washington","virginia"},"task_fields")
        wa=t["washington"]["node"]["id"]
        va=t["virginia"]["node"]["id"]
        require(t["task_id"]==task_id(wa,va) and by_id[wa]["framework_id"]==WA and
                by_id[va]["framework_id"]==VA,"task_identity")
        require(t["washington"]==context(wa,by_id,parents) and
                t["virginia"]==context(va,by_id,parents),"task_context")
    return {"nodes":len(nodes),"hierarchy_edges":len(edges),"directional_candidates":count,
            "sampled_queries":96,"primary_tasks":len(tasks),"cc_by_credited_rows":len(nodes)+len(edges),
            "frameworks":dict(sorted(Counter(r["framework_key"] for r in nodes).items()))}

def verify_data(root=ROOT):
    m=json.loads((root/MANIFEST).read_bytes())
    index=path_index(m)
    data={}
    total=0
    for r in m["generated"]:
        raw=resolve_data_path(root,r["path"],index=index).read_bytes()
        require(r["storage"]=="git_versioned" and len(raw)==r["size_bytes"]<=MAX_FILE
                and sha(raw)==r["sha256"] and blob_sha(raw)==r["git_blob_sha256"],
                "metadata_file_integrity")
        total+=len(raw)
        data[r["id"]]=json.loads(raw)
    require(len(data)==7 and total<=MAX_TOTAL,"metadata_file_set")
    report=validate_data(data)
    report.update(files=7,total_bytes=total,source_text_exported=False,api_calls=0)
    return report

if __name__=="__main__":
    print(json.dumps(verify_data(),sort_keys=True))
