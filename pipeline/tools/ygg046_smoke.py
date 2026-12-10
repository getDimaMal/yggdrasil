#!/usr/bin/env python3
"""YGG-046: synthetic connectivity/structured-output probe, not an academic audit."""
import argparse
import json
import os
import sys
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
        url = "https://generativelanguage.googleapis.com/v1beta/interactions"
        headers.update({"x-goog-api-key": key, "Api-Revision": "2026-05-20"})
        payload = {
            "model": model, "input": PROMPT, "store": False,
            "generation_config": {"max_output_tokens": 512},
            "response_format": {"type": "text", "mime_type": "application/json", "schema": SCHEMA},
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
            payload.update(max_tokens=512, provider={
                "allow_fallbacks": False, "require_parameters": True,
                "max_price": {"prompt": 0, "completion": 0, "request": 0},
            })
    return urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")

def parse(provider, body):
    if provider == "gemini":
        if body.get("status") != "completed":
            raise ValueError("incomplete")
        text = "".join(item["text"] for step in body.get("steps", [])
                       if step.get("type") == "model_output"
                       for item in step.get("content", []) if item.get("type") == "text")
    else:
        choice = body["choices"][0]
        if choice.get("finish_reason") != "stop":
            raise ValueError("incomplete")
        text = choice["message"]["content"]
    result = json.loads(text)
    if (not isinstance(result, dict) or set(result) != {"relation", "evidence_ids"}
            or result["relation"] != "equivalent"
            or not isinstance(result["evidence_ids"], list)
            or sorted(result["evidence_ids"]) != ["A", "B"]):
        raise ValueError("unexpected_synthetic_result")
    return result

def run(provider):
    env, model = MODELS[provider]
    record = {"provider": provider, "requested_model": model, "at": datetime.now(timezone.utc).isoformat()}
    key = os.environ.get(env)
    if not key:
        return record | {"status": "missing_key"}
    try:
        with OPENER.open(request(provider, key, model), timeout=45) as resp:
            body = json.loads(resp.read(1_000_000))
        actual = body.get("model")
        if actual != model:
            return record | {"status": "model_identity_unconfirmed", "model_matches": False}
        if provider == "openrouter":
            cost = body.get("usage", {}).get("cost")
            if cost is not None and float(cost) != 0:
                return record | {"status": "nonzero_cost"}
        result = parse(provider, body)
        return record | {"status": "pass", "model_matches": True, "result": result}
    except urllib.error.HTTPError as exc:
        return record | {"status": "http_error", "http_status": exc.code}
    except (urllib.error.URLError, TimeoutError, OSError):
        return record | {"status": "transport_error_unknown_outcome"}
    except (ValueError, KeyError, TypeError, IndexError):
        return record | {"status": "invalid_or_incomplete_response"}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--confirm-free", action="store_true",
                   help="Confirm free quota and no paid billing/fallback on all accounts.")
    p.add_argument("--self-test", action="store_true", help="Offline fixtures only.")
    args = p.parse_args()
    if args.self_test:
        obj = '{"relation":"equivalent","evidence_ids":["A","B"]}'
        assert parse("gemini", {"status":"completed","steps":[{"type":"model_output","content":[{"type":"text","text":obj}]}]})["relation"] == "equivalent"
        for provider in ("groq", "openrouter"):
            assert parse(provider, {"choices":[{"finish_reason":"stop","message":{"content":obj}}]})["evidence_ids"] == ["A","B"]
        for provider, (_, model) in MODELS.items():
            req = request(provider, "dummy", model)
            assert json.loads(req.data)["model"] == model
        print("Offline fixture checks passed; no live requests.")
        return 0
    if not args.confirm_free:
        p.error("Verify free-tier/billing settings before enabling live smoke tests.")
    missing = [provider for provider, (env, _) in MODELS.items() if not os.environ.get(env)]
    if missing:
        print(json.dumps({"status":"preflight_failed", "missing_providers": missing}))
        return 1
    rows = [run(provider) for provider in MODELS]
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0 if all(row["status"] == "pass" for row in rows) else 1

if __name__ == "__main__":
    sys.exit(main())
