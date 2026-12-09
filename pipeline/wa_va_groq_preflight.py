"""Real WA/VA pilot preflight: metadata only, no API call path.

Rebuild the frozen sample first. Verify every descriptor, including ancestors,
against the pinned source, then prepare request bodies in memory. Export only
hashes, counts, identifiers, licensing metadata and request sizes.
"""
import argparse
import hashlib
import json
from pathlib import Path

from ai_analytical_auditor import task_payload, encode
from learning_commons_frameworks import stream, URL, NODES_SHA, rights, strval, grades
from learning_commons_probe import RELEASE, CC_BY
from wa_va_verified_evidence import TASKS_SHA, verify_node
from wa_reconcile import read_verified, CASE_EXPORT_SHA
from llm_providers import GroqProvider, ProviderError, GROQ_MAX_BYTES, GROQ_MAX_OUTPUT

VERSION="wa-va-groq-preflight-v1"
LIMIT=4
RIGHTS_FILE=Path(__file__).parent/"source_rights"/"wa-va-lc-v1.17.0.json"

def sha(data):
    return hashlib.sha256(data).hexdigest()

def descriptors(tasks):
    out={}
    for task in tasks:
        for side in ("washington","virginia"):
            s=task[side]
            for n in [s["node"]]+[n for level in s["ancestors_by_distance"] for n in level]:
                if n["id"] in out and out[n["id"]]!=n:
                    raise ValueError("conflicting_descriptor")
                if n["license"]!=CC_BY or not n["attribution"].strip():
                    raise ValueError("missing_license_or_credit")
                out[n["id"]]=n
    return out

def enrich(tasks,case_rows):
    # The frozen task packet intentionally omits author and jurisdiction.
    # Recover them from the separately hash-verified framework metadata,
    # without changing task identity or rewriting the frozen input.
    by_id={r["id"]:r for r in case_rows}
    if len(by_id)!=len(case_rows):
        raise ValueError("duplicate_case_metadata")
    for task in tasks:
        for side in ("washington","virginia"):
            item=task[side]
            for n in [item["node"]]+[n for level in item["ancestors_by_distance"] for n in level]:
                row=by_id[n["id"]]
                if any(row.get(k,"")!=v for k,v in n.items()):
                    raise ValueError("frozen_descriptor_conflict")
                n.update(author=row["author"],jurisdiction=row["jurisdiction"])
    return tasks

def verify_descriptor(node,expected):
    p=node["properties"]
    if not rights(p) or not expected["attribution"].strip():
        raise ValueError("missing_source_rights_metadata")
    for field,actual in (
        ("id",node["identifier"]),("license",strval(p,"license")),
        ("attribution",strval(p,"attributionStatement")),
        ("author",strval(p,"author")),("case_uuid",strval(p,"caseIdentifierUUID")),
        ("case_uri",strval(p,"caseIdentifierURI")),("statement_code",strval(p,"statementCode")),
        ("grades",grades(p)),("jurisdiction",strval(p,"jurisdiction"))):
        if expected[field]!=actual:
            raise ValueError("source_descriptor_mismatch:"+field)
    if expected["source_version"]!=RELEASE:
        raise ValueError("source_release_mismatch")
    text=str(p.get("description") or "").strip()
    if (sha(text.encode()) if text else "")!=expected["description_sha256"]:
        raise ValueError("description_digest_mismatch")
    if text:
        return verify_node(node,expected)
    return {"descriptor":expected,"description":""}

def check_rights(review):
    # This module is intentionally dry-only, regardless of file changes.
    if (review.get("release")!=RELEASE or review.get("nodes_sha256")!=NODES_SHA
            or review.get("primary_tasks_sha256")!=TASKS_SHA
            or review.get("source_url")!=URL):
        raise ValueError("rights_record_source_mismatch")
    return {
        "dataset_catalog":review["dataset_catalog"]["status"],
        "external_api_processing":review["permissions"]["external_api_processing"],
        "public_derivative_output":review["permissions"]["public_derivative_output"],
        "groq_account_zdr":review["groq"]["account_zdr"],
        "live_enabled":False,
    }

def plan(tasks,verified,review,prior):
    if len(tasks)!=LIMIT or len({t["task_id"] for t in tasks})!=LIMIT:
        raise ValueError("frozen_pilot_size")
    wanted=descriptors(tasks)
    if set(wanted)!=set(verified):
        raise ValueError("incomplete_evidence")
    if any(verified[i]["descriptor"]!=wanted[i] for i in wanted):
        raise ValueError("verified_descriptor_mismatch")
    if prior["source_sha256"]!=NODES_SHA or prior["primary_tasks_sha256"]!=TASKS_SHA:
        raise ValueError("prior_sample_mismatch")
    reference={d["task_id"]:d for d in prior["decisions"]}
    provider=GroqProvider()
    rows=[]
    for t in tasks:
        tid=t["task_id"]
        if tid not in reference:
            raise ValueError("missing_prior_judgment")
        payload=task_payload(t,verified)
        ids=sorted(descriptors([t]))
        # No shortening of ancestors or replacement of source statements.
        try:
            body=provider.prepare(payload)
            raw=encode(body)
            request={"status":"ready_for_rights_review","request_sha256":sha(raw),
                "request_bytes":len(raw),"token_reservation_heuristic":len(raw)+GROQ_MAX_OUTPUT}
        except ProviderError as exc:
            if str(exc)!="request_size_limit":
                raise
            request={"status":"oversize_held","request_sha256":None,
                "request_bytes":None,"token_reservation_heuristic":None}
        rows.append({"task_id":tid,"evidence_ids":ids,
            "prior_judgment_status":"provisional_not_ground_truth",**request})
    return {"protocol":VERSION,"release":RELEASE,"source_url":URL,
        "source_sha256":NODES_SHA,"primary_tasks_sha256":TASKS_SHA,
        "model":provider.model,"rights":check_rights(review),
        "evidence":[{k:n[k] for k in ("id","case_uuid","case_uri","statement_code",
             "jurisdiction","description_sha256","license","attribution","author","source_version")}
             for _,n in sorted(wanted.items())],
        "tasks":rows,"verified_descriptors":len(wanted),
        "prepared_requests":sum(r["status"]=="ready_for_rights_review" for r in rows),
        "oversize_held":sum(r["status"]=="oversize_held" for r in rows),
        "source_text_exported":False,"request_body_exported":False,
        "api_calls":0,"accepted_labels":0,"main_graph_modified":False,
        "request_byte_limit":GROQ_MAX_BYTES}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tasks",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--case",type=Path,required=True)
    a=p.parse_args()
    review=json.loads(RIGHTS_FILE.read_text())
    check_rights(review)
    tasks=enrich(read_verified(a.tasks,TASKS_SHA)[:LIMIT],read_verified(a.case,CASE_EXPORT_SHA))
    wanted=descriptors(tasks)
    verified={}
    def consume(n):
        i=n["identifier"]
        if i in wanted:
            if i in verified:
                raise ValueError("duplicate_evidence")
            verified[i]=verify_descriptor(n,wanted[i])
    stream(URL,consume,512*1024*1024,NODES_SHA)
    prior=json.loads((Path(__file__).parent/"audits"/"wa_va_verified_review_batch_01.json").read_text())
    result=plan(tasks,verified,review,prior)
    a.output.mkdir(parents=True,exist_ok=True)
    (a.output/"preflight.json").write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k not in ("evidence","tasks")},sort_keys=True))

if __name__=="__main__":
    main()
