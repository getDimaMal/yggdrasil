"""YGG-046: three model-specific adapters for provisional WA/VA review.

Preparation and normalization are offline. No live academic executor, retries,
fallback, source fetches or canonical writes are implemented here.
"""
from dataclasses import dataclass, field, replace
from itertools import combinations
import hashlib
import json
import re
from pathlib import Path
from types import MappingProxyType

ROOT = Path(__file__).resolve().parents[3]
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
    id: str
    endpoint: str
    key_name: str


@dataclass(frozen=True)
class Model:
    id: str
    provider_id: str
    name: str


@dataclass(frozen=True)
class Validator:
    id: str
    model: Model
    provider: Provider
    protocol_id: str
    max_output: int


CONFIG = Path(__file__).resolve().parent / "config"
HISTORICAL_CONFIG = ROOT / "data/reviews/manifests/wa-va-math-multi-agent-v1-config.json"
HISTORICAL_CONFIG_BLOB = "a8d82f2d5f7a7747417ea62d2a0877d830c7182f5bdfeff757ffc983930a53db"

# Credential destinations are a security allowlist, not a model catalog.
# A new endpoint/credential pairing requires reviewed transport support.
_ALLOWED_CONNECTIONS = MappingProxyType({
    "groq": ("https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1/chat/completions", "OPENROUTER_API_KEY"),
})


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError("config_duplicate_key")
        result[key] = value
    return result


def _read_config(path, *, expected_blob=None):
    try:
        raw = path.read_bytes()
        if not 0 < len(raw) <= 100_000:
            raise ValidationError("config_size")
        if expected_blob is not None:
            actual = hashlib.sha256(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
            if actual != expected_blob:
                raise ValidationError("historical_config_digest")
        return json.loads(raw, object_pairs_hook=_unique_object)
    except ValidationError:
        raise
    except (OSError, ValueError, TypeError):
        raise ValidationError("config_read") from None


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", value)


def load_catalog(provider_rows, model_rows):
    """Build immutable catalogs from data; never read secrets or send requests."""
    if not isinstance(provider_rows, dict) or not isinstance(model_rows, dict):
        raise ValidationError("config_schema")
    providers = {}
    for ident, row in provider_rows.items():
        if (ident not in _ALLOWED_CONNECTIONS or not isinstance(row, dict)
                or set(row) != {"endpoint", "key_name"}
                or (row["endpoint"], row["key_name"]) != _ALLOWED_CONNECTIONS[ident]):
            raise ValidationError("config_provider")
        providers[ident] = Provider(ident, row["endpoint"], row["key_name"])
    models = {}
    seen = set()
    for ident, row in model_rows.items():
        if (not _identifier(ident) or not isinstance(row, dict)
                or set(row) != {"provider_id", "model_name"}
                or not isinstance(row["provider_id"], str)
                or row["provider_id"] not in providers
                or not isinstance(row["model_name"], str)
                or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,200}", row["model_name"])):
            raise ValidationError("config_model")
        key = (row["provider_id"], row["model_name"])
        if key in seen:
            raise ValidationError("config_duplicate_model")
        seen.add(key)
        models[ident] = Model(ident, *key)
    return MappingProxyType(providers), MappingProxyType(models)


def resolve_validator(providers, models, *, validator_id, model_id, protocol_id, max_output):
    """Resolve a reviewed specification; this is not execution authority."""
    if (not _identifier(validator_id) or not _identifier(model_id)
            or model_id not in models or not _identifier(protocol_id)
            or type(max_output) is not int or not 0 < max_output <= 32768):
        raise ValidationError("config_validator")
    model = models[model_id]
    return Validator(validator_id, model, providers[model.provider_id], protocol_id, max_output)


PROVIDERS, MODELS = load_catalog(_read_config(CONFIG / "providers.json"),
                                 _read_config(CONFIG / "models.json"))


def configured_validator(*, validator_id, model_id, protocol_id, max_output):
    return resolve_validator(PROVIDERS, MODELS, validator_id=validator_id,
                             model_id=model_id, protocol_id=protocol_id, max_output=max_output)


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


HISTORICAL_VALIDATORS, LEGACY_VALIDATORS, PILOT_VALIDATORS = _historical_validators()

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
    validator: Validator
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
                "validator_id": self.validator.id,
                "provider": self.validator.provider.id, "model": self.validator.model.name,
                "request_sha256": digest(self.body)}

def prepare(validator_id, task_id, payload, primary, evidence, scope):
    if validator_id not in HISTORICAL_VALIDATORS or scope not in ("synthetic", "frozen_wa_va"):
        raise ValidationError("unsupported_configuration")
    validator = HISTORICAL_VALIDATORS[validator_id]
    proto, protocol_sha = baseline()
    body = {"model": validator.model.name, "messages": [
        {"role": "system", "content": proto["system_instructions"]},
        {"role": "user", "content": encode(payload).decode()}],
        "stream": False, "response_format": proto["response_format"]}
    if validator.provider.id == "groq":
        body.update(reasoning_effort="low", max_completion_tokens=validator.max_output)
    else:
        body.update(max_tokens=validator.max_output, provider={
            "allow_fallbacks": False, "require_parameters": True,
            "max_price": {"prompt": 0, "completion": 0, "request": 0}})
        if scope == "frozen_wa_va":
            body["provider"].update(data_collection="deny", zdr=True)
    raw = encode(body)
    if len(raw) > REQUEST_LIMIT:
        raise ValidationError("request_size_limit")
    return Prepared(validator, task_id, scope, SOURCE_SHA if scope == "frozen_wa_va" else "",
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
        if body.get("model") != prepared.validator.model.name:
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
        if prepared.validator.provider.id == "openrouter":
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
    validators = {p.validator.id: p for p in prepared}
    if len(prepared) != 3 or set(validators) not in (set(LEGACY_VALIDATORS), set(PILOT_VALIDATORS)):
        raise ValidationError("validator_set")
    reference = validators["groq"]
    shared = ("scope", "task_id", "source_sha256", "tasks_sha256", "protocol_sha256",
              "payload_sha256", "primary_ids", "evidence_ids")
    for name, p in validators.items():
        if p.validator != HISTORICAL_VALIDATORS[name]:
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
