"""Freeze the seven metadata-only R03 files, never raw statements or prompts."""
import argparse
import json
from pathlib import Path
from collections import Counter

from verify_release_manifest import ROOT, MANIFEST, require, sha, blob_sha, verify
from learning_commons_frameworks import NODE_FIELDS, EDGE_FIELDS, ROOTS
from wa_va_review_packet import descriptor, task_id, index_hierarchy, context
from wa_va_matching import WA, VA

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

def freeze(root,generated_root,*,publish=False):
    manifest_path=root/MANIFEST
    m=json.loads(manifest_path.read_bytes())
    report=verify(root,m,generated_root=generated_root)
    require(report["generated_files_verified"]==7,"missing_generated_files")
    data={}
    payloads=[]
    total=0
    for r in m["generated"]:
        raw=(generated_root/r["stage"]/r["file"]).read_bytes()
        require(len(raw)<=MAX_FILE and sha(raw)==r["sha256"],"file_limit_or_digest")
        total+=len(raw)
        data[r["id"]]=json.loads(raw)
        dest=root/r["planned_path"]
        require(not dest.exists() or dest.read_bytes()==raw,"existing_file_differs")
        payloads.append((r,dest,raw))
    require(total<=MAX_TOTAL,"total_size_limit")
    counts=validate_data(data)
    report.update(counts,files=7,total_bytes=total,source_text_exported=False,
                  raw_archive_present=False,api_calls=0)
    if publish:
        for r,dest,raw in payloads:
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(raw)
            r.update(storage="git_versioned",size_bytes=len(raw),git_blob_sha256=blob_sha(raw))
        m["rights"]["scope"]="Four verified WA/VA pairs for API; seven metadata-only files validated against pinned CC BY 4.0 rows and hierarchy edges; no raw text or full dataset redistribution."
        m["metadata_publication"]={"policy":"selected_metadata_only_v1",
            "change_notice":"Extracted metadata, hashes, hierarchy and computed candidate rankings from Learning Commons v1.17.0; not official equivalence or endorsed alignment. Source author, attribution, license and CASE links retained in framework_nodes.json and hierarchy_edges.json; candidate IDs resolve to these records.",
            "validation":report}
        m["limitations"]=[s for s in m["limitations"] if "R03 remains open" not in s]
        m["limitations"].append("Persisted seven exact metadata outputs; full source descriptions and independent raw archive not included.")
        manifest_path.write_text(json.dumps(m,indent=2)+"\n",encoding="utf-8")
        require(verify(root,m)["generated_files_verified"]==7,"post_copy_verification")
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--generated-root",type=Path,required=True)
    p.add_argument("--publish",action="store_true")
    a=p.parse_args()
    print(json.dumps(freeze(ROOT,a.generated_root,publish=a.publish),sort_keys=True))

if __name__=="__main__":
    main()
