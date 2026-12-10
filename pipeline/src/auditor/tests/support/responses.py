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
