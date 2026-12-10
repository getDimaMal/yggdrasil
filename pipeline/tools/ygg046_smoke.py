#!/usr/bin/env python3
"""YGG-046: synthetic connectivity/structured-output probe, not an academic audit."""
import argparse
import json
import os
import sys
import subprocess
import tempfile
from pathlib import Path
import urllib.request
import urllib.error
from datetime import datetime, timezone

SCHEMA = {
    "type": "object",
    "properties": {
        "relation": {"type": "string", "enum": ["equivalent", "unrelated"]},
        "evidence_ids": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["relation", "evidence_ids"],
    "additionalProperties": False,
}
PROMPT = (
    "Synthetic smoke test only. A: Add two integers. "
    "B: Compute the sum of two integers. Classify the relation. "
    "Use evidence IDs A and B. Return only the requested JSON."
)
MODELS = {
    "groq": ("GROQ_API_KEY", "openai/gpt-oss-120b"),
    "gemini": ("GEMINI_API_KEY", "gemini-4-hydrogen"),
    "openrouter": ("OPENROUTER_API_KEY", "nvidia/nemotron-3.5-super-vl:free"),
}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

OPENER = urllib.request.build_opener(NoRedirect())

def request(provider, key, model):
    headers = {"Content-Type": "application/json"}
    if provider == "gemini":
        url = "https://generativelanguage.googleapis.com/v1beta/models/" + model + ":generateContent"
        headers["x-goog-api-key"] = key
        payload = {
            "contents": [{"role": "user", "parts": [{"text": PROMPT}]}],
            "generationConfig": {
                "candidateCount": 1, "maxOutputTokens": 2048,
                "thinkingConfig": {"thinkingLevel": "LOW", "includeThoughts": False},
                "responseMimeType": "application/json", "responseJsonSchema": SCHEMA,
            },
        }
    else:
        url = {
            "groq": "https://api.groq.com/openai/v1/chat/completions",
            "openrouter": "https://openrouter.ai/api/v1/chat/completions",
        }[provider]
        headers["Authorization"] = "Bearer " + key
        payload = {
            "model": model, "messages": [{"role": "user", "content": PROMPT}],
            "stream": False,
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "synthetic_relation", "strict": True, "schema": SCHEMA}},
        }
        if provider == "groq":
            payload.update(max_completion_tokens=512, reasoning_effort="low")
        else:
            payload.update(max_tokens=2048, provider={
                "allow_fallbacks": False, "require_parameters": True,
                "max_price": {"prompt": 0, "completion": 0, "request": 0},
            })
    return urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")

# Only fixed categories and numeric usage reach public CI logs. Never log
# response text, arbitrary error messages, raw bodies or credentials.
KNOWN_ERROR_CODES = {
    "model_permission_blocked_org", "model_permission_blocked_project",
    "permissions_error", "model_terms_required", "model_not_found",
    "model_decommissioned", "invalid_api_key", "rate_limit_exceeded",
    "invalid_request_error", "unsupported_country_region_territory",
    "PERMISSION_DENIED", "UNAVAILABLE", "RESOURCE_EXHAUSTED",
    "INVALID_ARGUMENT", "UNAUTHENTICATED", "NOT_FOUND", "INTERNAL",
}
FINISH_REASONS = {"stop", "length", "tool_calls", "content_filter", "error",
                  "completed", "failed", "incomplete", "cancelled"}

def safe_error(body):
    error = body.get("error", {}) if isinstance(body, dict) else {}
    if not isinstance(error, dict):
        return {"error_category": "unclassified"}
    for field in ("code", "status", "type"):
        val = error.get(field)
        if isinstance(val, str) and val in KNOWN_ERROR_CODES:
            return {"error_category": val}
    return {"error_category": "unclassified"}

def response_summary(provider, body):
    if not isinstance(body, dict):
        return {}
    info = {}
    if provider == "gemini":
        candidates = body.get("candidates")
        candidate = candidates[0] if isinstance(candidates, list) and candidates and isinstance(candidates[0], dict) else {}
        reason = {"STOP": "stop", "MAX_TOKENS": "length", "SAFETY": "content_filter"}.get(candidate.get("finishReason"))
        content = candidate.get("content", {})
        parts = content.get("parts", []) if isinstance(content, dict) else []
        info["has_text"] = any(isinstance(p, dict) and not p.get("thought") and isinstance(p.get("text"), str) and bool(p["text"]) for p in parts) if isinstance(parts, list) else False
        usage = body.get("usageMetadata")
        if isinstance(usage, dict):
            for field, name in (("promptTokenCount", "prompt_tokens"), ("candidatesTokenCount", "completion_tokens"),
                                ("thoughtsTokenCount", "reasoning_tokens"), ("totalTokenCount", "total_tokens")):
                val = usage.get(field)
                if type(val) is int and 0 <= val <= 10000000:
                    info[name] = val
    else:
        choices = body.get("choices")
        first = choices[0] if isinstance(choices, list) and choices else {}
        reason = first.get("finish_reason") if isinstance(first, dict) else None
        message = first.get("message", {}) if isinstance(first, dict) else {}
        info["has_text"] = isinstance(message, dict) and isinstance(message.get("content"), str) and bool(message["content"])
    info["finish_reason"] = reason if isinstance(reason, str) and reason in FINISH_REASONS else "unknown"
    usage = body.get("usage")
    if isinstance(usage, dict):
        for field in ("prompt_tokens", "completion_tokens", "total_tokens",
                      "total_input_tokens", "total_output_tokens", "total_thought_tokens"):
            val = usage.get(field)
            if type(val) is int and 0 <= val <= 10000000:
                info[field] = val
        details = usage.get("completion_tokens_details")
        val = details.get("reasoning_tokens") if isinstance(details, dict) else None
        if type(val) is int and 0 <= val <= 10000000:
            info["reasoning_tokens"] = val
    return info

class ProbeError(ValueError):
    pass

def parse(provider, body):
    if not isinstance(body, dict):
        raise ProbeError("invalid_envelope")
    if body.get("error"):
        raise ProbeError("provider_error_in_response")
    if provider == "gemini":
        candidates = body.get("candidates")
        if not isinstance(candidates, list) or len(candidates) != 1 or not isinstance(candidates[0], dict):
            raise ProbeError("missing_choice")
        candidate = candidates[0]
        if candidate.get("finishReason") == "MAX_TOKENS":
            raise ProbeError("output_token_limit")
        if candidate.get("finishReason") != "STOP":
            raise ProbeError("generation_incomplete")
        parts = candidate.get("content", {}).get("parts", [])
        text = "".join(p["text"] for p in parts if isinstance(p, dict)
                       and not p.get("thought") and isinstance(p.get("text"), str))
    else:
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise ProbeError("missing_choice")
        choice = choices[0]
        if choice.get("error"):
            raise ProbeError("provider_error_in_response")
        if choice.get("finish_reason") == "length":
            raise ProbeError("output_token_limit")
        if choice.get("finish_reason") != "stop":
            raise ProbeError("generation_incomplete")
        message = choice.get("message")
        if not isinstance(message, dict):
            raise ProbeError("missing_message")
        if message.get("refusal"):
            raise ProbeError("refusal")
        text = message.get("content")
    if not isinstance(text, str) or not text.strip():
        raise ProbeError("missing_text")
    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        raise ProbeError("invalid_json") from None
    if (not isinstance(result, dict) or set(result) != {"relation", "evidence_ids"}
            or result["relation"] not in ("equivalent", "unrelated")
            or not isinstance(result["evidence_ids"], list)
            or not all(isinstance(x, str) for x in result["evidence_ids"])):
        raise ProbeError("schema_mismatch")
    if result["relation"] != "equivalent" or sorted(result["evidence_ids"]) != ["A", "B"]:
        raise ProbeError("unexpected_synthetic_result")
    return result

def curl_request(provider, key, model):
    """Use documented HTTPS API transport; never follow redirects or retry."""
    if provider not in ("groq", "gemini") or model != MODELS[provider][1]:
        raise ProbeError("invalid_configuration")
    if not key or any(ord(c) < 32 or ord(c) == 127 or c in '"\\' for c in key):
        raise ProbeError("malformed_key")
    req = request(provider, key, model)
    auth = "Authorization: Bearer " if provider == "groq" else "x-goog-api-key: "
    with tempfile.TemporaryDirectory() as tmp:
        payload = Path(tmp) / "request.json"
        response = Path(tmp) / "response.json"
        payload.write_bytes(req.data)
        proc = subprocess.run(
            ["curl", "-q", "--silent", "--max-time", "45", "--proto", "=https",
             "--max-filesize", "1000000", "--config", "-",
             "--header", "Content-Type: application/json",
             "--data-binary", "@" + str(payload),
             "--output", str(response), "--write-out", "%{http_code}",
             req.full_url],
            input='header = "' + auth + key + '"\n',
            text=True, capture_output=True, timeout=50, check=False)
        if proc.returncode != 0 or len(proc.stdout) != 3 or not proc.stdout.isdigit():
            raise OSError("transport_unknown_outcome")
        status = int(proc.stdout)
        raw = response.read_bytes()
        if len(raw) > 1000000:
            raise ProbeError("response_size_limit")
        if status != 200:
            diagnostic = {"error_category": "unclassified"}
            try:
                diagnostic = safe_error(json.loads(raw))
            except (ValueError, TypeError):
                if raw.strip() == b"error code: 1010":
                    diagnostic = {"error_category": "edge_client_signature_1010"}
            return status, diagnostic
        return status, json.loads(raw)

def groq_curl(key, model):
    return curl_request("groq", key, model)

def run(provider):
    env, model = MODELS[provider]
    record = {"provider": provider, "requested_model": model, "at": datetime.now(timezone.utc).isoformat()}
    key = os.environ.get(env)
    if not key:
        return record | {"status": "missing_key"}
    try:
        if provider in ("groq", "gemini"):
            status, body = curl_request(provider, key, model)
            if status != 200:
                return record | {"status": "http_error", "http_status": status} | body
        else:
            with OPENER.open(request(provider, key, model), timeout=45) as resp:
                body = json.loads(resp.read(1_000_000))
        record["http_status"] = 200
        record.update(response_summary(provider, body))
        if not isinstance(body, dict):
            raise ProbeError("invalid_envelope")
        if body.get("error"):
            return record | {"status": "provider_error_in_response"} | safe_error(body)
        actual = body.get("modelVersion") if provider == "gemini" else body.get("model")
        if actual != model:
            return record | {"status": "model_identity_unconfirmed", "model_matches": False}
        record["model_matches"] = True
        if provider == "openrouter":
            usage = body.get("usage")
            cost = usage.get("cost") if isinstance(usage, dict) else None
            record["reported_zero_cost"] = None if cost is None else float(cost) == 0
            if record["reported_zero_cost"] is False:
                return record | {"status": "nonzero_cost"}
        result = parse(provider, body)
        return record | {"status": "pass", "result": result}
    except urllib.error.HTTPError as exc:
        diagnostic = {"error_category": "unclassified"}
        try:
            with exc:
                diagnostic = safe_error(json.loads(exc.read(8192)))
        except (ValueError, OSError, TypeError):
            pass
        return record | {"status": "http_error", "http_status": exc.code} | diagnostic
    except (urllib.error.URLError, TimeoutError, OSError, subprocess.TimeoutExpired):
        return record | {"status": "transport_error_unknown_outcome"}
    except ProbeError as exc:
        return record | {"status": "invalid_or_incomplete_response", "failure_kind": str(exc)}
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return record | {"status": "invalid_or_incomplete_response", "failure_kind": "invalid_envelope"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--confirm-free", action="store_true",
                   help="Confirm free quota and no paid billing/fallback on all accounts.")
    p.add_argument("--self-test", action="store_true", help="Offline fixtures only.")
    p.add_argument("--providers", nargs="+", choices=tuple(MODELS), default=list(MODELS),
                   help="Explicit subset; each provider at most once.")
    args = p.parse_args()
    if len(args.providers) != len(set(args.providers)):
        p.error("Duplicate providers are not allowed.")
    if args.self_test:
        obj = '{"relation":"equivalent","evidence_ids":["A","B"]}'
        assert parse("gemini", {"candidates":[{"finishReason":"STOP","content":{"parts":[{"thought":True,"text":"ignored"},{"text":obj}]}}]})["relation"] == "equivalent"
        for provider in ("groq", "openrouter"):
            assert parse(provider, {"choices":[{"finish_reason":"stop","message":{"content":obj}}]})["evidence_ids"] == ["A","B"]
        for provider, (_, model) in MODELS.items():
            req = request(provider, "dummy", model)
            if provider == "gemini":
                assert req.full_url == "https://generativelanguage.googleapis.com/v1beta/models/" + model + ":generateContent"
                assert json.loads(req.data)["generationConfig"]["responseJsonSchema"] == SCHEMA
            else:
                assert json.loads(req.data)["model"] == model
        # No raw errors or model output in diagnostic records.
        assert safe_error({"error": {"code": "model_permission_blocked_project", "message": "private"}}) == {"error_category": "model_permission_blocked_project"}
        assert safe_error({"error": {"code": "secret-shaped-unknown"}}) == {"error_category": "unclassified"}
        assert safe_error({"error": {"status": "UNAVAILABLE"}}) == {"error_category": "UNAVAILABLE"}
        assert response_summary("openrouter", {"choices": [{"finish_reason": "length", "message": {"content": "private"}}], "usage": {"completion_tokens": 512}}) == {"has_text": True, "finish_reason": "length", "completion_tokens": 512}
        for fixture, expected in [
            ({"choices": [{"finish_reason": "length", "message": {"content": ""}}]}, "output_token_limit"),
            ({"choices": [{"finish_reason": "stop", "message": {"content": "not JSON"}}]}, "invalid_json"),
            ({"choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]}, "schema_mismatch"),
            ({"choices": [{"finish_reason": "stop", "message": {"content": ""}}]}, "missing_text"),
        ]:
            try:
                parse("openrouter", fixture)
            except ProbeError as exc:
                assert str(exc) == expected
            else:
                raise AssertionError("invalid response accepted")
        routing = json.loads(request("openrouter", "dummy", MODELS["openrouter"][1]).data)
        assert routing["max_tokens"] == 2048
        assert routing["model"].endswith(":free")
        assert routing["provider"] == {"allow_fallbacks": False, "require_parameters": True, "max_price": {"prompt": 0, "completion": 0, "request": 0}}
        # Exercise curl transport without network or actual credentials.
        from unittest.mock import patch
        def fake_curl(args, **kwargs):
            assert args[0:2] == ["curl", "-q"]
            assert "--retry" not in args and "--location" not in args
            assert "fixture-key" not in " ".join(args)
            assert kwargs["input"] == 'header = "Authorization: Bearer fixture-key"\n'
            assert args[-1] == "https://api.groq.com/openai/v1/chat/completions"
            assert json.loads(Path(args[args.index("--data-binary") + 1][1:]).read_bytes())["model"] == MODELS["groq"][1]
            Path(args[args.index("--output") + 1]).write_text("error code: 1010")
            return subprocess.CompletedProcess(args, 0, stdout="403", stderr="")
        with patch("subprocess.run", side_effect=fake_curl) as transport:
            assert groq_curl("fixture-key", MODELS["groq"][1]) == (403, {"error_category": "edge_client_signature_1010"})
            assert transport.call_count == 1
        def fake_gemini_curl(args, **kwargs):
            assert "--retry" not in args and "--location" not in args
            assert "fixture-key" not in " ".join(args)
            assert kwargs["input"] == 'header = "x-goog-api-key: fixture-key"\n'
            assert args[-1] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
            Path(args[args.index("--output") + 1]).write_text(json.dumps({"modelVersion": MODELS["gemini"][1], "candidates":[{"finishReason":"STOP","content":{"parts":[{"text":obj}]}}]}))
            return subprocess.CompletedProcess(args, 0, stdout="200", stderr="")
        with patch("subprocess.run", side_effect=fake_gemini_curl) as transport:
            status, body = curl_request("gemini", "fixture-key", MODELS["gemini"][1])
            assert status == 200 and parse("gemini", body)["relation"] == "equivalent"
            assert transport.call_count == 1
        print("Offline fixture checks passed; no live requests.")
        return 0
    if not args.confirm_free:
        p.error("Verify free-tier/billing settings before enabling live smoke tests.")
    missing = [provider for provider in args.providers if not os.environ.get(MODELS[provider][0])]
    if missing:
        print(json.dumps({"status":"preflight_failed", "missing_providers": missing}))
        return 1
    rows = [run(provider) for provider in args.providers]
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0 if all(row["status"] == "pass" for row in rows) else 1

if __name__ == "__main__":
    sys.exit(main())
