"""One authorized synthetic request; no source data, retry, fallback or raw logs."""
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

MODEL = "meta/muse-ember-1.1:free"
URL = "https://openrouter.ai/api/v1/chat/completions"
SCHEMA = {"type": "object", "additionalProperties": False,
          "required": ["relation", "evidence_ids"],
          "properties": {"relation": {"type": "string", "enum": ["equivalent", "unrelated"]},
                         "evidence_ids": {"type": "array", "items": {"type": "string"}}}}
BODY = {"model": MODEL, "messages": [{"role": "user", "content":
        "Synthetic test only. A: Add two integers. B: Compute the sum of two integers. Classify the relation; cite both IDs."}],
        "stream": False, "max_tokens": 2048,
        "response_format": {"type": "json_schema", "json_schema": {"name": "synthetic_relation", "strict": True, "schema": SCHEMA}},
        "provider": {"allow_fallbacks": False, "require_parameters": True,
                     "max_price": {"prompt": 0, "completion": 0, "request": 0}}}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def main():
    record = {"model": MODEL, "at": datetime.now(timezone.utc).isoformat()}
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        print(json.dumps(record | {"status": "missing_key"}))
        return 1
    try:
        req = urllib.request.Request(URL, data=json.dumps(BODY).encode(),
                                      headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"}, method="POST")
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=45) as resp:
            raw = resp.read(1000001)
            record["http_status"] = resp.status
        if len(raw) > 1000000:
            raise ValueError("response_limit")
        body = json.loads(raw)
        if body.get("model") != MODEL:
            raise ValueError("model_identity")
        record["model_matches"] = True
        choices = body["choices"]
        if len(choices) != 1 or choices[0].get("finish_reason") != "stop":
            raise ValueError("incomplete_response")
        msg = choices[0]["message"]
        if msg.get("refusal") or msg.get("tool_calls"):
            raise ValueError("unexpected_response")
        usage = body["usage"]
        cost = usage.get("cost")
        if type(cost) not in (float, int) or cost != 0:
            raise ValueError("zero_cost_not_confirmed")
        record["reported_zero_cost"] = True
        for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
            if type(usage[k]) is not int or usage[k] < 0:
                raise ValueError("usage")
            record[k] = usage[k]
        d = json.loads(msg["content"])
        if not isinstance(d, dict) or set(d) != {"relation", "evidence_ids"} or d["relation"] != "equivalent" or d["evidence_ids"] not in (["A","B"],["B","A"]):
            raise ValueError("schema_or_answer")
        record["status"] = "pass"
    except urllib.error.HTTPError as exc:
        record.update(status="http_error", http_status=exc.code)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        record.update(status="invalid_response")
    except (OSError, TimeoutError):
        record.update(status="transport_unknown_outcome")
    print(json.dumps(record, sort_keys=True))
    return 0 if record["status"] == "pass" else 1

if __name__ == "__main__":
    sys.exit(main())
