"""Shared synthetic provider response fixture."""
import json

DECISION = {"relation": "equivalent", "grade_comparison": "same_or_overlapping",
            "rationale": "Both require integer addition.", "wa_components": ["addition"],
            "va_components": ["addition"], "evidence_ids": ["A", "B"]}

def envelope(p, decision=None):
    return {"model": p.validator.model.name, "choices": [{"finish_reason": "stop",
            "message": {"content": json.dumps(DECISION if decision is None else decision)}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30,
                      **({"cost": 0} if p.validator.provider.id == "openrouter" else {})}}


def provider_wire_fixture(prepared):
    """Fabricate an offline alternate-provider wire contract, never a pilot model."""
    from dataclasses import replace
    import json
    from auditor.models.contracts import Provider, Model
    from auditor.models.wire import build_request

    provider = Provider("openrouter", "https://example.invalid/chat", "FIXTURE_API_KEY")
    model = Model("wire-fixture", provider.id, "fixture/not-a-real-model")
    validator = replace(prepared.validator, id="wire-fixture", model=model, provider=provider)
    original = json.loads(prepared.body)
    raw = build_request(validator, original["messages"][0]["content"],
        original["response_format"], json.loads(original["messages"][1]["content"]),
        strict_privacy=True)
    return replace(prepared, validator=validator, body=raw)
