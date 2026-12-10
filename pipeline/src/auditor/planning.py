"""Frozen research inputs, source reconstruction and candidate plans.

The metadata views are not executable requests or authorization.
Source reconstruction is explicit; importing this module performs no network I/O.
"""
from dataclasses import dataclass
import json
from pathlib import Path

from auditor.adapters import (BASE, LEGACY_VALIDATORS, PILOT_VALIDATORS, PROTOCOL, SOURCE_SHA,
    TASK_SHA, baseline, digest, encode, frozen_tasks, prepare_review, validate_decision)
from auditor.ledger import HEX, make_plan, require

# Immutable research input, not a transient engineering report.
EVIDENCE = Path(__file__).resolve().parents[3] / "data/reviews/manifests/wa-va-math-multi-agent-v1.json"
EVIDENCE_BLOB = "84aff04317c6644adde32292d3fa9d4b6bc63b9bb53ab0e001867089c6eb5cb5"
VALIDATORS = ("groq_qwen", "groq_oss20")
MINUTE_TOKENS = 8000
DAILY_TOKENS = 200000
RESERVED_TOKENS = 43362

def load_frozen_preparation():
    raw = EVIDENCE.read_bytes()
    require(digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            == EVIDENCE_BLOB, "academic_evidence_digest")
    report = json.loads(raw)
    require(report["schema"] == "yggdrasil-groq-academic-preparation-v1"
            and report["cohort"] == "groq_only"
            and report["source_sha256"] == SOURCE_SHA
            and report["mode"] == "source_reconstruction_only"
            and report["verified_descriptors"] == 35
            and report["historical_matches"] == 4
            and report["provider_calls"] == report["canonical_changes"] == report["paid_budget"] == 0
            and report["execution_authorized"] is False
            and report["allocated_requests"] == 8
            and report["allocated_tokens"] == RESERVED_TOKENS
            and report["local_minute_tokens"] == MINUTE_TOKENS
            and report["local_daily_tokens"] == DAILY_TOKENS, "academic_evidence_scope")
    ids = [t["task_id"] for t in frozen_tasks()]
    require([t["task_id"] for t in report["tasks"]] == ids
            and all(t["historical_request_matches"] is True for t in report["tasks"]),
            "academic_task_set")
    rows = report["new_requests"]
    require([(r["task_id"], r["validator"]) for r in rows] ==
            [(tid, v) for tid in ids for v in VALIDATORS], "academic_request_set")
    require(len({r["request_sha256"] for r in rows}) == 8
            and sum(r["reserved_tokens"] for r in rows) == RESERVED_TOKENS,
            "academic_reservation")
    for task in report["tasks"]:
        require([r["validator"] for r in task["requests"]] == list(PILOT_VALIDATORS),
                "academic_task_cohort")
        for r in task["requests"][1:]:
            expected = dict(r, task_id=task["task_id"],
                payload_sha256=task["payload_sha256"], reserved_tokens=r["reservation_floor"]+256)
            require(expected in rows and HEX.fullmatch(r["request_sha256"])
                    and r["reservation_floor"] == r["request_bytes"]+PILOT_VALIDATORS[r["validator"]].max_output
                    and expected["reserved_tokens"] <= MINUTE_TOKENS, "academic_reservation")
    return report

def verify_reconstruction(report):
    """Check the live source reconstruction metadata against pinned evidence."""
    frozen = load_frozen_preparation()
    require(all(encode(report.get(k)) == encode(frozen[k]) for k in (
        "mode", "cohort", "source_sha256", "verified_descriptors",
        "historical_matches", "tasks", "new_requests", "allocated_requests",
        "allocated_tokens", "local_minute_tokens", "local_daily_tokens",
        "paid_budget", "provider_calls", "canonical_changes", "execution_authorized")),
        "academic_reconstruction_mismatch")
    return frozen

def candidate_plan(prepared, *, activation_id, approval_ref, revision, expires_at, rights_ref):
    """Bind only exact frozen requests, not a live claim or authorization."""
    report = load_frozen_preparation()
    prepared = tuple(prepared)
    require(len(prepared) == 8, "academic_request_set")
    expected = {(r["task_id"],r["validator"]):r for r in report["new_requests"]}
    reservations = {}
    for p in prepared:
        r = expected.pop((p.task_id, p.validator.id), None)
        require(r is not None and p.scope == "frozen_wa_va"
                and p.source_sha256 == SOURCE_SHA and p.tasks_sha256 == TASK_SHA
                and p.validator == PILOT_VALIDATORS[r["validator"]]
                and p.protocol_sha256 == baseline()[1]
                and p.payload_sha256 == r["payload_sha256"]
                and p.identity["request_sha256"] == r["request_sha256"]
                and len(p.body) == r["request_bytes"], "academic_request_binding")
        # Rebuild from the pinned descriptions; the body alone is not authority.
        payload = json.loads(json.loads(p.body)["messages"][1]["content"])
        descriptions = {}
        for side in ("washington", "virginia"):
            ctx = payload[side]
            for node in [ctx["requirement"]] + [n for level in ctx["ancestors_by_distance"] for n in level]:
                require(node["id"] not in descriptions or descriptions[node["id"]] == node["description"],
                        "academic_description_conflict")
                descriptions[node["id"]] = node["description"]
        require(p == prepare_review(r["validator"], p.task_id, descriptions),
                "academic_request_binding")
        reservations[r["request_sha256"]] = r["reserved_tokens"]
    require(not expected, "academic_request_set")
    return make_plan(activation_id=activation_id, approval_ref=approval_ref,
        revision=revision, expires_at=expires_at, prepared=prepared,
        reservations=reservations, provider_budgets={"groq":{"requests":8,"tokens":RESERVED_TOKENS}},
        rights_ref=rights_ref, paid_budget=0)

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
    from sources import rights, grades, strval
    from common import RELEASE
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
    from sources import stream
    from common import URL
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
            and previous["identity"]["model"]==LEGACY_VALIDATORS["groq"].model.name,"history_model")
        result=previous["result"]
        require(result["source_sha256"]==SOURCE_SHA and result["primary_tasks_sha256"]==TASK_SHA,
                "history_source")
        descriptions={k:found[k] for k in groups[tid]}
        prepared=[prepare_review(n,tid,descriptions) for n in (PILOT_VALIDATORS if groq_pilot else LEGACY_VALIDATORS)]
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
            "requests":[{"validator":p.validator.id,"request_bytes":len(p.body),
                "reservation_floor":len(p.body)+p.validator.max_output,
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

@dataclass(frozen=True)
class ReceiptIdentity:
    identity: dict
    validator: object
    primary_ids: tuple
    evidence_ids: tuple

def frozen_receipt_views():
    tasks={t["task_id"]:t for t in frozen_tasks()}
    protocol_hash=baseline()[1]
    views={}
    attempts=[]
    for row in load_frozen_preparation()["new_requests"]:
        p=PILOT_VALIDATORS[row["validator"]]
        task=tasks[row["task_id"]]
        primary=tuple(task[s]["node"]["id"] for s in ("washington","virginia"))
        ids=set(primary)
        for s in ("washington","virginia"):
            ids.update(n["id"] for level in task[s]["ancestors_by_distance"] for n in level)
        identity={"protocol":PROTOCOL,"baseline_protocol_sha256":protocol_hash,
            "scope":"frozen_wa_va","task_id":row["task_id"],"source_sha256":SOURCE_SHA,
            "tasks_sha256":TASK_SHA,"payload_sha256":row["payload_sha256"],
            "validator_id":p.id,"provider":p.provider.id,"model":p.model.name,
            "request_sha256":row["request_sha256"]}
        views[row["request_sha256"]]=ReceiptIdentity(identity,p,primary,tuple(sorted(ids)))
        attempts.append({"identity":identity,"reserved_tokens":row["reserved_tokens"]})
    return views,sorted(attempts,key=lambda a:a["identity"]["request_sha256"])
