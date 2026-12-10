"""WA/VA multi-agent v1: pinned scientific method and historical profile.

No transport, journal or runtime dependencies; source retrieval is injected.
"""
from dataclasses import dataclass, replace
from itertools import combinations
import json
from pathlib import Path
from types import MappingProxyType
from auditor.contracts import PreparedRequest, Validator, ValidationError, REQUEST_LIMIT, FAILURES
from auditor.integrity import encode, digest, HEX, require
from auditor.providers.catalog import _read_config, load_catalog, resolve_validator
from auditor.providers.adapters import build_request, normalize as normalize_response

ROOT = Path(__file__).parents[4]
PROTOCOL = "wa-va-multi-agent-v1"
BASE = ROOT / "data/reviews/wa-va-math"
PROTOCOL_BLOB = "57f386462b17d9a568e3b361af921068e8d237ccb0fbde897c3c369be11a560e"
TASK_SHA = "c1b1c2f08822006b57bcb59502862e0d3a47d8458022c9f3e02b015b2cb97902"
SOURCE_SHA = "8ae4e62a17659116eebaf40d12d9f28d46be1487dfe357bd42a6c77368ed71f0"

HISTORICAL_CONFIG = ROOT / "data/reviews/manifests/wa-va-math-multi-agent-v1-config.json"
HISTORICAL_CONFIG_BLOB = "a8d82f2d5f7a7747417ea62d2a0877d830c7182f5bdfeff757ffc983930a53db"

def _historical_validators():
    snapshot = _read_config(HISTORICAL_CONFIG, expected_blob=HISTORICAL_CONFIG_BLOB)
    if (not isinstance(snapshot, dict) or set(snapshot) != {
            "schema", "protocol_id", "providers", "models", "validators", "cohorts"}
            or snapshot["schema"] != "yggdrasil-validator-config-snapshot-v1"
            or snapshot["protocol_id"] != PROTOCOL):
        raise ValidationError("historical_config_schema")
    providers, models = load_catalog(snapshot["providers"], snapshot["models"])
    validators = {ident: resolve_validator(providers, models, validator_id=ident,
                    protocol_id=snapshot["protocol_id"], **row)
                  for ident, row in snapshot["validators"].items()}
    cohorts = snapshot["cohorts"]
    if (set(cohorts) != {"legacy", "pilot"} or
            set(cohorts["legacy"]) | set(cohorts["pilot"]) != set(validators)):
        raise ValidationError("historical_config_cohorts")
    return (MappingProxyType(validators),
            MappingProxyType({n: validators[n] for n in cohorts["legacy"]}),
            MappingProxyType({n: validators[n] for n in cohorts["pilot"]}))

def historical_validators():
    return _historical_validators()[0]


def legacy_validators():
    return _historical_validators()[1]


def pilot_validators():
    return _historical_validators()[2]


def baseline():
    raw = (BASE / "protocol.json").read_bytes()
    if digest(b"blob " + str(len(raw)).encode() + b"\0" + raw) != PROTOCOL_BLOB:
        raise ValidationError("baseline_protocol_digest")
    return json.loads(raw), digest(raw)

def frozen_tasks():
    raw = (BASE / "primary_tasks.json").read_bytes()
    if digest(raw) != TASK_SHA:
        raise ValidationError("task_snapshot_digest")
    return json.loads(raw)[:4]

def render_payload(task, descriptions):
    """Resolve exact source descriptions supplied by the caller; never fetch them."""
    expected = set()
    primary = []
    def entry(node):
        ident = node["id"]
        expected.add(ident)
        text = descriptions.get(ident, "")
        if not isinstance(text, str):
            raise ValidationError("description_type")
        text = text.strip()
        if (digest(text.encode()) if text else "") != node["description_sha256"]:
            raise ValidationError("description_digest")
        return {"id": ident, "code": node["statement_code"], "grades": node["grades"],
                "description": text}
    payload = {}
    for side in ("washington", "virginia"):
        context = task[side]
        primary.append(context["node"]["id"])
        payload[side] = {"requirement": entry(context["node"]),
                         "ancestors_by_distance": [[entry(n) for n in group]
                                                   for group in context["ancestors_by_distance"]]}
    if set(descriptions) - expected:
        raise ValidationError("unexpected_description_id")
    return payload, tuple(primary), tuple(sorted(expected))

def prepare(validator_id, task_id, payload, primary, evidence, scope):
    validators = historical_validators()
    if validator_id not in validators or scope not in ("synthetic", "frozen_wa_va"):
        raise ValidationError("unsupported_configuration")
    validator = validators[validator_id]
    proto, protocol_sha = baseline()
    raw = build_request(validator, proto["system_instructions"], proto["response_format"],
                        payload, strict_privacy=scope == "frozen_wa_va")
    return PreparedRequest(validator, task_id, scope, SOURCE_SHA if scope == "frozen_wa_va" else "",
                    TASK_SHA if scope == "frozen_wa_va" else "", protocol_sha,
                    digest(encode(payload)), primary, evidence, raw)


def prepare_review(validator_id, task_id, descriptions, *, public_training=False):
    """Offline preparation; strict privacy remains default.

    Explicit public_training opt-in applies only to the pinned four-task
    CC BY subset and the two OpenRouter validators. It is not approval
    to send data: route terms, attribution and production authorization
    still require separate review. No caller-supplied policy for other data.
    """
    if type(public_training) is not bool:
        raise ValidationError("public_training_policy")
    task = next((t for t in frozen_tasks() if t["task_id"] == task_id), None)
    if task is None:
        raise ValidationError("task_outside_pilot")
    if public_training:
        if validator_id not in ("openrouter_nemotron", "openrouter_muse"):
            raise ValidationError("public_training_provider")
        for side in ("washington", "virginia"):
            ctx = task[side]
            for node in [ctx["node"]] + [n for group in ctx["ancestors_by_distance"] for n in group]:
                if (node.get("license") != "https://creativecommons.org/licenses/by/4.0/"
                        or not isinstance(node.get("attribution"), str)
                        or not node["attribution"].strip()
                        or node.get("source_version") != "v1.17.0"):
                    raise ValidationError("public_training_source_rights")
    payload, primary, evidence = render_payload(task, descriptions)
    p = prepare(validator_id, task_id, payload, primary, evidence, "frozen_wa_va")
    if not public_training:
        return p
    body = json.loads(p.body)
    body["provider"]["data_collection"] = "allow"
    body["provider"].pop("zdr")
    raw = encode(body)
    if len(raw) > REQUEST_LIMIT:
        raise ValidationError("request_size_limit")
    return replace(p, body=raw)

def prepare_synthetic(validator_id):
    payload = {
        "washington": {"requirement": {"id": "A", "code": "A", "grades": "2",
                                       "description": "Add two integers."}, "ancestors_by_distance": []},
        "virginia": {"requirement": {"id": "B", "code": "B", "grades": "2",
                                     "description": "Compute the sum of two integers."}, "ancestors_by_distance": []}}
    return prepare(validator_id, "synthetic-addition-v1", payload, ("A", "B"), ("A", "B"), "synthetic")

def validate_decision(prepared, decision):
    schema = baseline()[0]["response_format"]["json_schema"]["schema"]
    if not isinstance(decision, dict) or set(decision) != set(schema["required"]):
        raise ValidationError("response_schema")
    for key in ("relation", "grade_comparison"):
        if decision[key] not in schema["properties"][key]["enum"]:
            raise ValidationError("response_label")
    if not isinstance(decision["rationale"], str) or not decision["rationale"].strip():
        raise ValidationError("response_rationale")
    for key in ("wa_components", "va_components", "evidence_ids"):
        if not isinstance(decision[key], list) or not all(isinstance(x, str) and x.strip() for x in decision[key]):
            raise ValidationError("response_schema")
    ids = decision["evidence_ids"]
    if len(set(ids)) != len(ids) or not set(prepared.primary_ids) <= set(ids) <= set(prepared.evidence_ids):
        raise ValidationError("evidence_binding")
    return decision

def normalize(prepared, raw):
    return normalize_response(prepared, raw, validate_decision=validate_decision)


def compare(prepared, records):
    """Compare three independently prepared model responses. Never accept a label."""
    validators = {p.validator.id: p for p in prepared}
    if len(prepared) != 3 or set(validators) not in (set(legacy_validators()), set(pilot_validators())):
        raise ValidationError("validator_set")
    reference = validators["groq"]
    shared = ("scope", "task_id", "source_sha256", "tasks_sha256", "protocol_sha256",
              "payload_sha256", "primary_ids", "evidence_ids")
    for name, p in validators.items():
        if p.validator != historical_validators()[name]:
            raise ValidationError("validator_configuration")
        if any(getattr(reference, k) != getattr(p, k) for k in shared):
            raise ValidationError("incomparable_inputs")
    results = {}
    for record in records:
        name = record.get("identity", {}).get("validator_id")
        if name not in validators or name in results or record["identity"] != validators[name].identity:
            raise ValidationError("receipt_binding")
        status = record.get("status")
        if status == "provisional":
            validate_decision(validators[name], record.get("decision"))
            results[name] = {"status": status, "relation": record["decision"]["relation"],
                             "grade_comparison": record["decision"]["grade_comparison"]}
        elif status in FAILURES:
            results[name] = {"status": status}
        else:
            raise ValidationError("receipt_status")
    results = {name: {"provider": p.validator.provider.id, "model": p.validator.model.name,
                      **results.get(name, {"status": "not_run"})}
               for name, p in sorted(validators.items())}
    complete = all(x["status"] == "provisional" for x in results.values())
    pairwise = []
    for a, b in combinations(results, 2):
        comparable = results[a]["status"] == results[b]["status"] == "provisional"
        pairwise.append({"validators": [a, b],
                         "relation_agreement": results[a]["relation"] == results[b]["relation"] if comparable else None,
                         "grade_agreement": results[a]["grade_comparison"] == results[b]["grade_comparison"] if comparable else None})
    relation_agreement = all(x["relation_agreement"] for x in pairwise) if complete else None
    grade_agreement = all(x["grade_agreement"] for x in pairwise) if complete else None
    return {"protocol": PROTOCOL, "task_id": reference.task_id, "payload_sha256": reference.payload_sha256,
            "validators": results, "pairwise": pairwise, "relation_agreement": relation_agreement,
            "grade_agreement": grade_agreement, "accepted_relation": None,
            "status": "pending_independent_review" if complete else "incomplete",
            "canonical_changes": 0}

# Immutable research input, not a transient engineering report.
EVIDENCE = ROOT / "data/reviews/manifests/wa-va-math-multi-agent-v1.json"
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
        require([r["validator"] for r in task["requests"]] == list(pilot_validators()),
                "academic_task_cohort")
        for r in task["requests"][1:]:
            expected = dict(r, task_id=task["task_id"],
                payload_sha256=task["payload_sha256"], reserved_tokens=r["reservation_floor"]+256)
            require(expected in rows and HEX.fullmatch(r["request_sha256"])
                    and r["reservation_floor"] == r["request_bytes"]+pilot_validators()[r["validator"]].max_output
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

def frozen_reservations(prepared):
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
                and p.validator == pilot_validators()[r["validator"]]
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
    return reservations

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

def reconstruct(source_stream, *, groq_pilot=False):
    """Reconstruct verified source in memory; no model calls or output."""
    tasks=frozen_tasks()
    nodes,groups=descriptors(tasks)
    found={}
    def consume(row):
        ident=row["identifier"]
        if ident in nodes:
            require(ident not in found,"source_duplicate")
            found[ident]=verify_node(nodes[ident],row["properties"])
    source_stream(consume, SOURCE_SHA)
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
            and previous["identity"]["model"]==legacy_validators()["groq"].model.name,"history_model")
        result=previous["result"]
        require(result["source_sha256"]==SOURCE_SHA and result["primary_tasks_sha256"]==TASK_SHA,
                "history_source")
        descriptions={k:found[k] for k in groups[tid]}
        prepared=[prepare_review(n,tid,descriptions) for n in (pilot_validators() if groq_pilot else legacy_validators())]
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
    validator: Validator
    primary_ids: tuple
    evidence_ids: tuple

def frozen_receipt_views():
    tasks={t["task_id"]:t for t in frozen_tasks()}
    protocol_hash=baseline()[1]
    views={}
    attempts=[]
    for row in load_frozen_preparation()["new_requests"]:
        p=pilot_validators()[row["validator"]]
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

def validate_identity(i):
    require(i["protocol"] == PROTOCOL and i["scope"] in ("synthetic", "frozen_wa_va"),
            "journal_scope")
    p = historical_validators().get(i["validator_id"])
    require(p is not None and (i["provider"], i["model"]) == (p.provider.id, p.model.name),
            "journal_model")
    for k in ("source_sha256", "tasks_sha256"):
        require(isinstance(i[k], str) and (bool(HEX.fullmatch(i[k]))
                if i["scope"] == "frozen_wa_va" else i[k] == ""), "journal_digest")

# Frozen workflow provenance and experiment-specific execution policy.
REPOSITORY = "getDimaMal/yggdrasil"
BRANCH = "refs/heads/feature/ai-auditor/ygg-046-multi-agent-validation"
ACTOR = "getDimaMal"
WORKFLOW = REPOSITORY + "/.github/workflows/ygg046-academic-pilot.yml@" + BRANCH
JOB = "academic_pilot"
SPACING_SECONDS = 61
MAX_BATCH_SECONDS = 1100
MAX_REQUESTS = 8

def validate_live_decision(prepared, decision):
    validate_decision(prepared, decision)
    require("OFFLINE FIXTURE ONLY" not in decision["rationale"],"result_fixture_marker")
