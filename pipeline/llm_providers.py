"""Provider boundary for the common analytical audit schema.

No retries, provider fallback, tools or automatic plan upgrades.
Only Groq synthetic execution is enabled by the current workflow.
"""
import json
import time
import subprocess
import tempfile
from pathlib import Path
from typing import Protocol

from ai_analytical_auditor import (
    INSTRUCTIONS, SCHEMA, encode, request_body, call_api,
)

GROQ_MODEL = "openai/gpt-oss-120b"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MAX_OUTPUT = 1200
GROQ_MAX_BYTES = 6000
MAX_RESPONSE = 1024 * 1024


class ProviderError(RuntimeError):
    """Safe diagnostic; never contains a request body or credential."""


class LLMProvider(Protocol):
    name: str
    model: str
    def prepare(self, payload: dict) -> dict: ...
    def complete(self, body: dict, key: str) -> tuple[dict, dict]: ...


class OpenAIProvider:
    name = "openai"
    model = "gpt-6.1-terra"

    def prepare(self, payload):
        return request_body(payload)

    def complete(self, body, key):
        return call_api(body, key)


def safe_integer(value):
    try:
        n = int(value)
        return n if n >= 0 else None
    except (ValueError, TypeError):
        return None


class GroqProvider:
    name = "groq"
    model = GROQ_MODEL

    def prepare(self, payload):
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": INSTRUCTIONS},
                {"role": "user", "content": json.dumps(payload, sort_keys=True,
                                                     ensure_ascii=False)},
            ],
            "reasoning_effort": "low",
            "max_completion_tokens": GROQ_MAX_OUTPUT,
            "stream": False,
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "educational_relation", "strict": True, "schema": SCHEMA}},
        }
        if len(encode(body)) > GROQ_MAX_BYTES:
            raise ProviderError("request_size_limit")
        return body

    def complete(self, body, key):
        if not key or body.get("model") != self.model:
            raise ProviderError("configuration_missing_or_invalid")
        if len(encode(body)) > GROQ_MAX_BYTES:
            raise ProviderError("request_size_limit")
        if any(c in key for c in '\r\n"\\'):
            raise ProviderError("malformed_key")
        start = time.monotonic()
        # Use documented curl transport. Authorization stays in stdin, never
        # in process arguments, public artifacts, or logs. No redirects/retries.
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                request_file, response_file, header_file = (
                    root/"request.json", root/"response.json", root/"headers")
                request_file.write_bytes(encode(body))
                proc = subprocess.run([
                    "curl", "--silent", "--max-time", "90", "--proto", "=https",
                    "--max-filesize", str(MAX_RESPONSE), "--config", "-",
                    "--header", "Content-Type: application/json",
                    "--data-binary", "@"+str(request_file),
                    "--dump-header", str(header_file),
                    "--output", str(response_file), "--write-out", "%{http_code}",
                    GROQ_URL],
                    input='header = "Authorization: Bearer '+key+'"\n',
                    text=True, capture_output=True, timeout=95, check=False)
                if proc.returncode != 0 or not proc.stdout.isdigit():
                    raise ProviderError("transport_unknown_outcome")
                status = int(proc.stdout)
                if status == 429:
                    raise ProviderError("quota_pause_429")
                if status != 200:
                    raise ProviderError("http_"+str(status))
                raw = response_file.read_bytes()
                headers = {}
                for line in header_file.read_text(encoding="iso-8859-1").splitlines():
                    if ":" in line:
                        h,v=line.split(":",1)
                        headers[h.lower()] = v.strip()
                quota = {h: safe_integer(headers.get(h)) for h in (
                    "x-ratelimit-limit-requests", "x-ratelimit-limit-tokens",
                    "x-ratelimit-remaining-requests", "x-ratelimit-remaining-tokens")}
        except (OSError, subprocess.TimeoutExpired):
            raise ProviderError("transport_unknown_outcome") from None
        if len(raw) > MAX_RESPONSE:
            raise ProviderError("response_size_limit")
        try:
            data = json.loads(raw)
            if len(data["choices"]) != 1:
                raise ValueError
            choice = data["choices"][0]
            if choice["finish_reason"] != "stop":
                raise ProviderError("incomplete_completion")
            message = choice["message"]
            if message.get("refusal") or message.get("tool_calls"):
                raise ProviderError("refusal_or_unexpected_tool")
            result = json.loads(message["content"])
            usage = data["usage"]
            meta = {"provider": self.name, "requested_model": self.model,
                    "model": data["model"], "response_id": data["id"],
                    "input_tokens": safe_integer(usage["prompt_tokens"]),
                    "output_tokens": safe_integer(usage["completion_tokens"]),
                    "total_tokens": safe_integer(usage["total_tokens"]),
                    "elapsed_ms": round((time.monotonic()-start)*1000),
                    "quota_headers": quota}
            if any(meta[k] is None for k in ("input_tokens","output_tokens","total_tokens")):
                raise ValueError
        except (ValueError, KeyError, TypeError, IndexError):
            raise ProviderError("invalid_api_response") from None
        return result, meta
