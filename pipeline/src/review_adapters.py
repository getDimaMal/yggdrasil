"""YGG-046: three model-specific adapters for provisional WA/VA review.

Preparation and normalization are offline. No live academic executor, retries,
fallback, source fetches or canonical writes are implemented here.
"""
from dataclasses import dataclass, field, replace
from itertools import combinations
import hashlib
import json
from pathlib import Path
from types import MappingProxyType

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = "wa-va-multi-agent-v1"
BASE = ROOT / "data/reviews/wa-va-math"
PROTOCOL_BLOB = "57f386462b17d9a568e3b361af921068e8d237ccb0fbde897c3c369be11a560e"
TASK_SHA = "c1b1c2f08822006b57bcb59502862e0d3a47d8458022c9f3e02b015b2cb97902"
SOURCE_SHA = "8ae4e62a17659116eebaf40d12d9f28d46be1487dfe357bd42a6c77368ed71f0"
RESPONSE_LIMIT = 1_000_000
REQUEST_LIMIT = 6000

class ValidationError(ValueError):
    """Fixed diagnostic, not provider data."""

@dataclass(frozen=True)
class Provider:
    validator_id: str
    name: str
    model: str
    endpoint: str
    key_name: str
    max_output: int

PROVIDERS = MappingProxyType({
    "groq": Provider("groq", "groq", "openai/gpt-oss-120b",
                     "https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY", 1200),
    "openrouter_nemotron": Provider("openrouter_nemotron", "openrouter", "nvidia/nemotron-3.5-super-vl:free",
                           "https://openrouter.ai/api/v1/chat/completions", "OPENROUTER_API_KEY", 2048),
    "openrouter_muse": Provider("openrouter_muse", "openrouter", "meta/muse-ember-1.1:free",
                           "https://openrouter.ai/api/v1/chat/completions", "OPENROUTER_API_KEY", 2048),
})

# Historical fixtures retain their original cohort.
GROQ_PILOT = MappingProxyType({
    "groq": PROVIDERS["groq"],
    "groq_qwen": Provider("groq_qwen", "groq", "qwen/qwen3.8-27b",
                          "https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY", 1200),
    "groq_oss20": Provider("groq_oss20", "groq", "openai/gpt-oss-20b",
                           "https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY", 1200),
})
ALL_PROVIDERS = MappingProxyType({**PROVIDERS, **GROQ_PILOT})

def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")

def digest(value):
    return hashlib.sha256(value).hexdigest()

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

@dataclass(frozen=True)
class Prepared:
    provider: Provider
    task_id: str
    scope: str
    source_sha256: str
    tasks_sha256: str
    protocol_sha256: str
    payload_sha256: str
    primary_ids: tuple
    evidence_ids: tuple
    body: bytes = field(repr=False)
    @property
    def identity(self):
        return {"protocol": PROTOCOL, "baseline_protocol_sha256": self.protocol_sha256,
                "scope": self.scope, "task_id": self.task_id, "source_sha256": self.source_sha256,
                "tasks_sha256": self.tasks_sha256, "payload_sha256": self.payload_sha256,
                "validator_id": self.provider.validator_id,
                "provider": self.provider.name, "model": self.provider.model,
                "request_sha256": digest(self.body)}

def prepare(validator_id, task_id, payload, primary, evidence, scope):
    if validator_id not in ALL_PROVIDERS or scope not in ("synthetic", "frozen_wa_va"):
        raise ValidationError("unsupported_configuration")
    provider = ALL_PROVIDERS[validator_id]
    proto, protocol_sha = baseline()
    body = {"model": provider.model, "messages": [
        {"role": "system", "content": proto["system_instructions"]},
        {"role": "user", "content": encode(payload).decode()}],
        "stream": False, "response_format": proto["response_format"]}
    if provider.name == "groq":
        body.update(reasoning_effort="low", max_completion_tokens=provider.max_output)
    else:
        body.update(max_tokens=provider.max_output, provider={
            "allow_fallbacks": False, "require_parameters": True,
            "max_price": {"prompt": 0, "completion": 0, "request": 0}})
        if scope == "frozen_wa_va":
            body["provider"].update(data_collection="deny", zdr=True)
    raw = encode(body)
    if len(raw) > REQUEST_LIMIT:
        raise ValidationError("request_size_limit")
    return Prepared(provider, task_id, scope, SOURCE_SHA if scope == "frozen_wa_va" else "",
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
    """Return validated structured output, not the raw envelope or reasoning."""
    if not isinstance(raw, bytes) or len(raw) > RESPONSE_LIMIT:
        raise ValidationError("response_size")
    try:
        body = json.loads(raw)
        if not isinstance(body, dict) or body.get("error"):
            raise ValidationError("provider_error")
        if body.get("model") != prepared.provider.model:
            raise ValidationError("model_identity")
        choices = body["choices"]
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValidationError("choice_count")
        choice = choices[0]
        if choice.get("finish_reason") != "stop" or choice.get("error"):
            raise ValidationError("incomplete_response")
        msg = choice["message"]
        if msg.get("refusal") or msg.get("tool_calls"):
            raise ValidationError("unexpected_response")
        decision = validate_decision(prepared, json.loads(msg["content"]))
        usage = body["usage"]
        counts = {k: usage[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens")}
        if any(type(v) is not int or v < 0 for v in counts.values()) or counts["total_tokens"] != counts["prompt_tokens"] + counts["completion_tokens"]:
            raise ValidationError("usage_binding")
        if prepared.provider.name == "openrouter":
            cost = usage.get("cost")
            if type(cost) not in (float, int) or cost != 0:
                raise ValidationError("zero_cost_not_confirmed")
            counts["reported_zero_cost"] = True
        return {"identity": prepared.identity, "status": "provisional", "decision": decision,
                "usage": counts, "response_sha256": digest(raw)}
    except ValidationError:
        raise
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        raise ValidationError("invalid_response") from None

FAILURES = frozenset(("http_error", "transport_unknown_outcome", "invalid_response",
                      "unavailable", "not_run", "response_size", "provider_error",
                      "model_identity", "choice_count", "incomplete_response", "unexpected_response",
                      "response_schema", "response_label", "response_rationale",
                      "evidence_binding", "usage_binding", "zero_cost_not_confirmed"))

def failure(prepared, reason):
    if reason not in FAILURES:
        raise ValidationError("invalid_failure")
    return {"identity": prepared.identity, "status": reason}

def compare(prepared, records):
    """Compare three independently prepared model responses. Never accept a label."""
    validators = {p.provider.validator_id: p for p in prepared}
    if len(prepared) != 3 or set(validators) not in (set(PROVIDERS), set(GROQ_PILOT)):
        raise ValidationError("validator_set")
    reference = validators["groq"]
    shared = ("scope", "task_id", "source_sha256", "tasks_sha256", "protocol_sha256",
              "payload_sha256", "primary_ids", "evidence_ids")
    for name, p in validators.items():
        if p.provider != ALL_PROVIDERS[name]:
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
    results = {name: {"provider": p.provider.name, "model": p.provider.model,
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
