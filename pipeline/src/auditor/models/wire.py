"""Pure, deterministic OpenAI-compatible wire contracts.

No network, credentials, destination policy or execution authority. The
adapter and the versioned scientific protocol share these exact encodings.
"""
import json
from auditor.models.integrity import ValidationError
from auditor.models.integrity import encode, digest, require

REASONING_WIRE = "chat-completions-reasoning-v1"
ZERO_COST_WIRE = "chat-completions-zero-cost-v1"
WIRE_PROTOCOLS = frozenset((REASONING_WIRE, ZERO_COST_WIRE))

FAILURES = frozenset(("http_error", "transport_unknown_outcome", "invalid_response",
                      "unavailable", "not_run", "response_size", "provider_error",
                      "model_identity", "choice_count", "incomplete_response", "unexpected_response",
                      "response_schema", "response_label", "response_rationale",
                      "evidence_binding", "usage_binding", "zero_cost_not_confirmed"))

REQUEST_LIMIT = 6000
RESPONSE_LIMIT = 1_000_000


def build_request(validator, instructions, response_format, payload, *, strict_privacy=False):
    require(validator.provider.wire_protocol in WIRE_PROTOCOLS, "request_provider_contract")
    body = {"model": validator.model.name, "messages": [
        {"role": "system", "content": instructions},
        {"role": "user", "content": encode(payload).decode()}],
        "stream": False, "response_format": response_format}
    if validator.provider.wire_protocol == REASONING_WIRE:
        body.update(reasoning_effort=validator.reasoning_effort, max_completion_tokens=validator.max_output)
    else:
        body.update(max_tokens=validator.max_output, provider={
            "allow_fallbacks": False, "require_parameters": True,
            "max_price": {"prompt": 0, "completion": 0, "request": 0}})
        if strict_privacy:
            body["provider"].update(data_collection="deny", zdr=True)
    raw = encode(body)
    if len(raw) > REQUEST_LIMIT:
        raise ValidationError("request_size_limit")
    return raw

def public_training_body(prepared):
    """Frame an explicitly reviewed public-data option; no execution grant."""
    require(prepared.validator.provider.wire_protocol == ZERO_COST_WIRE, "public_training_provider")
    body = json.loads(prepared.body)
    body["provider"]["data_collection"] = "allow"
    body["provider"].pop("zdr")
    raw = encode(body)
    if len(raw) > REQUEST_LIMIT:
        raise ValidationError("request_size_limit")
    return raw


def normalize(prepared, raw, *, validate_decision):
    """Return validated structured output, not the raw envelope or reasoning."""
    require(prepared.validator.provider.wire_protocol in WIRE_PROTOCOLS, "request_provider_contract")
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
        if prepared.validator.provider.wire_protocol == ZERO_COST_WIRE:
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

def failure(prepared, reason):
    if reason not in FAILURES:
        raise ValidationError("invalid_failure")
    return {"identity": prepared.identity, "status": reason}

def receipt_usage_counts(prepared, usage):
    """Validate technical usage for the normalized wire format."""
    require(prepared.validator.provider.wire_protocol in WIRE_PROTOCOLS, "request_provider_contract")
    keys = {"prompt_tokens", "completion_tokens", "total_tokens"}
    extra = {"reported_zero_cost"} if prepared.validator.provider.wire_protocol == ZERO_COST_WIRE else set()
    require(isinstance(usage,dict) and set(usage)==keys|extra,"result_usage")
    if extra:
        require(usage["reported_zero_cost"] is True,"result_cost")
    return {k:usage[k] for k in keys}
