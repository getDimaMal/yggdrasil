"""Read-only reconstruction of four historical Groq requests.

No provider calls, secrets, raw text output, or canonical modifications.
Only source-digest verified descriptions exist in process memory.
"""
import json
from review_adapters import (BASE, PROVIDERS, GROQ_PILOT, SOURCE_SHA, TASK_SHA, frozen_tasks,
                             prepare_review, validate_decision, digest, encode)
from review_ledger import require
from sources import stream, rights, grades, strval
from common import URL, RELEASE

HISTORY_BLOB = "4d1b72d650ce34c5ec5d8bff677242f17d4bff0acd42e7113b95cb6075c60def"

def descriptors(tasks):
    nodes={}
    per_task={}
    for task in tasks:
        group={}
        for side in ("washington","virginia"):
            ctx=task[side]
            for node in [ctx["node"]]+[n for level in ctx["ancestors_by_distance"] for n in level]:
                ident=node["id"]
                require(ident not in nodes or nodes[ident]==node,"descriptor_conflict")
                nodes[ident]=group[ident]=node
        per_task[task["task_id"]]=group
    return nodes,per_task

def verify_node(node,props):
    require(rights(props) and node["license"]==props["license"]
        and node["attribution"]==props["attributionStatement"]
        and node["source_version"]==RELEASE
        and node["statement_code"]==strval(props,"statementCode")
        and node["grades"]==grades(props)
        and node["case_uuid"]==strval(props,"caseIdentifierUUID")
        and node["case_uri"]==strval(props,"caseIdentifierURI"),"source_metadata")
    text=strval(props,"description").strip()
    require((digest(text.encode()) if text else "")==node["description_sha256"],
            "source_description_digest")
    return text

def reconstruct(*,groq_pilot=False):
    """Reconstruct verified source in memory; no model calls or output."""
    tasks=frozen_tasks()
    nodes,groups=descriptors(tasks)
    found={}
    def consume(row):
        ident=row["identifier"]
        if ident in nodes:
            require(ident not in found,"source_duplicate")
            found[ident]=verify_node(nodes[ident],row["properties"])
    stream(URL,consume,512*1024*1024,SOURCE_SHA)
    require(set(found)==set(nodes),"source_missing")
    raw=(BASE/"ai/wa_va_groq_pilot_v1.json").read_bytes()
    require(digest(b"blob "+str(len(raw)).encode()+b"\0"+raw)==HISTORY_BLOB,"history_digest")
    old=json.loads(raw)
    require(old["source"]["nodes_sha256"]==SOURCE_SHA
        and old["source"]["primary_tasks_sha256"]==TASK_SHA,"history_source")
    attempts={a["task_id"]:a for a in old["attempts"]}
    require(len(old["attempts"])==len(attempts)==4 and set(attempts)==set(groups),"history_coverage")
    reports=[]
    new_prepared=[]
    for task in tasks:
        tid=task["task_id"]
        previous=attempts[tid]
        require(previous["state"]=="provisional" and previous["provider"]=="groq"
            and previous["identity"]["model"]==PROVIDERS["groq"].model,"history_model")
        result=previous["result"]
        require(result["source_sha256"]==SOURCE_SHA and result["primary_tasks_sha256"]==TASK_SHA,
                "history_source")
        descriptions={k:found[k] for k in groups[tid]}
        prepared=[prepare_review(n,tid,descriptions) for n in (GROQ_PILOT if groq_pilot else PROVIDERS)]
        g=prepared[0]
        if groq_pilot:
            new_prepared.extend(prepared[1:])
        validate_decision(g,result["decision"])
        require(all(p.payload_sha256==g.payload_sha256 for p in prepared),"payload_mismatch")
        matches=g.identity["request_sha256"]==previous["request_sha256"]
        require(matches,"history_request_mismatch")
        reports.append({"task_id":tid,"historical_request_matches":matches,
            "historical_actual_tokens":previous["actual_tokens"],
            "historical_reserved_tokens":previous["token_reservation"],
            "payload_sha256":g.payload_sha256,
            "requests":[{"validator":p.provider.validator_id,"request_bytes":len(p.body),
                "reservation_floor":len(p.body)+p.provider.max_output,
                "request_sha256":p.identity["request_sha256"]} for p in prepared]})
    report={"mode":"source_reconstruction_only","verified_descriptors":len(nodes),
        "source_sha256":SOURCE_SHA,"historical_matches":sum(r["historical_request_matches"] for r in reports),
        "tasks":reports,"provider_calls":0,"canonical_changes":0}
    if groq_pilot:
        requests=[dict(r,task_id=t["task_id"],payload_sha256=t["payload_sha256"],reserved_tokens=r["reservation_floor"]+256) for t in reports for r in t["requests"] if r["validator"]!="groq"]
        require(len(requests)==8 and len({r["request_sha256"] for r in requests})==8,"pilot_coverage")
        require(all(r["reserved_tokens"]<=8000 for r in requests),"minute_budget")
        require(sum(r["reserved_tokens"] for r in requests)<=200000,"daily_budget")
        report.update(cohort="groq_only",new_requests=requests,allocated_requests=8,
                      allocated_tokens=sum(r["reserved_tokens"] for r in requests),
                      local_minute_tokens=8000,local_daily_tokens=200000,
                      paid_budget=0,execution_authorized=False,
                      reservation_note="byte count plus output cap plus 256; local estimate, not provider token guarantee")
    return report,tuple(new_prepared)

def main(*, groq_pilot=False, verify_frozen=False, verify_reservation=False, verify_claim=False, verify_transport=False, verify_publication=False):
    require(not verify_publication or verify_claim, "arguments")
    require(not verify_transport or verify_claim, "arguments")
    require(not verify_claim or verify_frozen, "arguments")
    require(not verify_reservation or verify_frozen, "arguments")
    require(not verify_frozen or groq_pilot, "arguments")
    report,new_prepared=reconstruct(groq_pilot=groq_pilot)
    if verify_frozen:
        from review_academic_plan import verify_reconstruction, candidate_plan
        verify_reconstruction(report)
        candidate = candidate_plan(new_prepared, activation_id="offline-check", approval_ref="not-authorized",
            revision="d6adace5243ed16cec6f4369b919749ca0a88a036ea01b2b55e05ea6ce0d1860",
            expires_at="2000-01-01T00:00:00+00:00", rights_ref="not-authorized")
        report.update(frozen_match=True, candidate_plan_sha256=digest(encode(candidate)))
    if verify_reservation:
        from review_academic_reservation import verify_local_reservation
        report["reservation_rehearsal"] = verify_local_reservation(new_prepared, revision=candidate["revision"])
    if verify_claim:
        from review_academic_reservation import verify_local_claim
        report["publication_rehearsal" if verify_publication else "transport_rehearsal" if verify_transport else "claim_rehearsal"] = verify_local_claim(
            new_prepared, revision=candidate["revision"], transport=verify_transport, publication=verify_publication)
    print(json.dumps(report,sort_keys=True))

if __name__=="__main__":
    try:
        import sys
        require(sys.argv[1:] in ([],["--groq-pilot"],["--verify-frozen-groq"],["--verify-frozen-reservation"],["--verify-frozen-claim"],["--verify-frozen-transport"],["--verify-frozen-publication"]),"arguments")
        main(groq_pilot=bool(sys.argv[1:]), verify_frozen=sys.argv[1:] in (["--verify-frozen-groq"],["--verify-frozen-reservation"],["--verify-frozen-claim"],["--verify-frozen-transport"],["--verify-frozen-publication"]),
             verify_reservation=sys.argv[1:]==["--verify-frozen-reservation"],
             verify_claim=sys.argv[1:] in (["--verify-frozen-claim"],["--verify-frozen-transport"],["--verify-frozen-publication"]),
             verify_transport=sys.argv[1:]==["--verify-frozen-transport"],
             verify_publication=sys.argv[1:]==["--verify-frozen-publication"])
    except Exception:
        raise SystemExit("historical_reconstruction_failed") from None
