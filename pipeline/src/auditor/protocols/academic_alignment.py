"""Versioned academic alignment methodology for WA/VA academic requirements.

No file, network, provider selection, resource or experiment dependencies.
Historical field names and directed labels are deliberately retained.
"""
from itertools import combinations
from auditor.models.integrity import ValidationError
from auditor.models.wire import FAILURES
from auditor.models.integrity import digest, require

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

def validate_decision(prepared, decision, *, schema):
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

def compare(prepared, records, *, expected_validators, schema, protocol_id):
    """Compare explicitly selected validators. Never accept a label."""
    prepared = tuple(prepared)
    validators = {p.validator.id: p for p in prepared}
    if len(prepared) < 2 or len(validators) != len(prepared) or set(validators) != set(expected_validators):
        raise ValidationError("validator_set")
    reference = next(iter(validators.values()))
    shared = ("scope", "task_id", "source_sha256", "tasks_sha256", "protocol_sha256",
              "payload_sha256", "primary_ids", "evidence_ids")
    for name, p in validators.items():
        if p.validator != expected_validators[name] or p.validator.protocol_id != protocol_id:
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
            validate_decision(validators[name], record.get("decision"), schema=schema)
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
    return {"protocol_id": protocol_id, "task_id": reference.task_id, "payload_sha256": reference.payload_sha256,
            "validators": results, "pairwise": pairwise, "relation_agreement": relation_agreement,
            "grade_agreement": grade_agreement, "accepted_relation": None,
            "status": "pending_independent_review" if complete else "incomplete",
            "canonical_changes": 0}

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

def synthetic_payload():
    payload = {
        "washington": {"requirement": {"id": "A", "code": "A", "grades": "2",
                                       "description": "Add two integers."}, "ancestors_by_distance": []},
        "virginia": {"requirement": {"id": "B", "code": "B", "grades": "2",
                                     "description": "Compute the sum of two integers."}, "ancestors_by_distance": []}}
    return "synthetic-addition-v1", payload, ("A", "B"), ("A", "B")


def payload_descriptions(payload):
    descriptions = {}
    for side in ("washington", "virginia"):
        ctx = payload[side]
        for node in [ctx["requirement"]] + [n for level in ctx["ancestors_by_distance"] for n in level]:
            require(node["id"] not in descriptions or descriptions[node["id"]] == node["description"],
                    "academic_description_conflict")
            descriptions[node["id"]] = node["description"]
    return descriptions


def evidence_ids(task):
    primary = tuple(task[s]["node"]["id"] for s in ("washington", "virginia"))
    ids = set(primary)
    for s in ("washington", "virginia"):
        ids.update(n["id"] for level in task[s]["ancestors_by_distance"] for n in level)
    return primary, tuple(sorted(ids))
