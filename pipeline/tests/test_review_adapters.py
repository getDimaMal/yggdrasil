import copy
import json
import unittest
from dataclasses import replace

from review_adapters import (
    PROVIDERS, ValidationError, baseline, compare, digest, encode, failure,
    frozen_tasks, normalize, prepare_review, prepare_synthetic, render_payload,
)

DECISION = {"relation": "equivalent", "grade_comparison": "same_or_overlapping",
            "rationale": "Both require integer addition.", "wa_components": ["addition"],
            "va_components": ["addition"], "evidence_ids": ["A", "B"]}

def envelope(p, decision=None):
    return {"model": p.provider.model, "choices": [{"finish_reason": "stop",
            "message": {"content": json.dumps(DECISION if decision is None else decision)}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30,
                      **({"cost": 0} if p.provider.name == "openrouter" else {})}}

class MultiAgentTests(unittest.TestCase):
    def setUp(self):
        self.g, self.o = [prepare_synthetic(n) for n in PROVIDERS]

    def test_shared_prompt_schema_and_pins(self):
        g, o = (json.loads(p.body) for p in (self.g, self.o))
        self.assertEqual(g["messages"], o["messages"])
        self.assertEqual(g["response_format"], o["response_format"])
        self.assertEqual(g["response_format"], baseline()[0]["response_format"])
        self.assertEqual(self.g.payload_sha256, self.o.payload_sha256)
        self.assertNotEqual(self.g.identity["request_sha256"], self.o.identity["request_sha256"])
        self.assertEqual(self.g.identity["request_sha256"], digest(self.g.body))
        self.assertFalse(g["stream"])
        self.assertEqual(g["reasoning_effort"], "low")
        self.assertTrue(o["model"].endswith(":free"))
        self.assertEqual(o["provider"], {"allow_fallbacks": False, "require_parameters": True,
                                        "max_price": {"prompt": 0, "completion": 0, "request": 0}})
        self.assertNotIn("Add two integers", repr(self.g))

    def test_normalization_and_provenance(self):
        for p in (self.g, self.o):
            raw = encode(envelope(p))
            r = normalize(p, raw)
            self.assertEqual(r["identity"], p.identity)
            self.assertEqual(r["response_sha256"], digest(raw))
            self.assertEqual(r["decision"], DECISION)
            self.assertEqual(r["status"], "provisional")
            self.assertNotIn("choices", r)

    def test_response_rejections(self):
        for p in (self.g, self.o):
            for change in (
                lambda e: e.update(model="unknown"),
                lambda e: e["choices"][0].update(finish_reason="length"),
                lambda e: e["choices"][0]["message"].update(content="not JSON"),
                lambda e: e["choices"][0]["message"].update(tool_calls=[{}]),
                lambda e: e["usage"].update(total_tokens=31),
            ):
                e = envelope(p)
                change(e)
                with self.assertRaises(ValidationError):
                    normalize(p, encode(e))
        for ids in (["A"], ["A", "B", "C"], ["A", "A", "B"]):
            with self.assertRaisesRegex(ValidationError, "evidence_binding"):
                normalize(self.g, encode(envelope(self.g, dict(DECISION, evidence_ids=ids))))
        for cost in (None, 0.01, False):
            e = envelope(self.o)
            e["usage"]["cost"] = cost
            with self.assertRaisesRegex(ValidationError, "zero_cost"):
                normalize(self.o, encode(e))

    def test_agreement_never_accepts(self):
        records = [normalize(p, encode(envelope(p))) for p in (self.g, self.o)]
        result = compare([self.g, self.o], records)
        self.assertTrue(result["relation_agreement"])
        self.assertTrue(result["grade_agreement"])
        self.assertIsNone(result["accepted_relation"])
        self.assertEqual(result["canonical_changes"], 0)
        self.assertEqual(result["status"], "pending_independent_review")

    def test_disagreement_and_missing(self):
        a = normalize(self.g, encode(envelope(self.g)))
        b = normalize(self.o, encode(envelope(self.o, dict(DECISION, relation="unrelated"))))
        self.assertFalse(compare([self.g, self.o], [a, b])["relation_agreement"])
        for records in ([a], [a, failure(self.o, "unavailable")]):
            r = compare([self.g, self.o], records)
            self.assertIsNone(r["relation_agreement"])
            self.assertEqual(r["status"], "incomplete")
            self.assertIsNone(r["accepted_relation"])

    def test_incomparable_and_duplicate_receipts(self):
        a = normalize(self.g, encode(envelope(self.g)))
        with self.assertRaisesRegex(ValidationError, "incomparable_inputs"):
            compare([self.g, replace(self.o, payload_sha256="other")], [a])
        with self.assertRaisesRegex(ValidationError, "receipt_binding"):
            compare([self.g, self.o], [a, a])
        tampered = copy.deepcopy(a)
        tampered["identity"]["request_sha256"] = "other"
        with self.assertRaisesRegex(ValidationError, "receipt_binding"):
            compare([self.g, self.o], [tampered])
        with self.assertRaisesRegex(ValidationError, "unsupported_configuration"):
            prepare_synthetic("gemini")

    def test_context_and_frozen_task_scope(self):
        def node(i, text):
            return {"id": i, "statement_code": i, "grades": "2",
                    "description_sha256": digest(text.encode())}
        task = {"washington": {"node": node("A", "first"),
                               "ancestors_by_distance": [[node("C", "context")]]},
                "virginia": {"node": node("B", "second"), "ancestors_by_distance": []}}
        descriptions = {"A": " first ", "B": "second", "C": "context"}
        payload, primary, evidence = render_payload(task, descriptions)
        self.assertEqual(primary, ("A", "B"))
        self.assertEqual(evidence, ("A", "B", "C"))
        self.assertEqual(payload["washington"]["ancestors_by_distance"][0][0]["description"], "context")
        with self.assertRaisesRegex(ValidationError, "description_digest"):
            render_payload(task, {"A": "first", "B": "second"})
        with self.assertRaisesRegex(ValidationError, "unexpected_description_id"):
            render_payload(task, dict(descriptions, D="extra"))
        self.assertEqual(len(frozen_tasks()), 4)
        with self.assertRaisesRegex(ValidationError, "task_outside_pilot"):
            prepare_review("groq", "unknown", {})
        with self.assertRaisesRegex(ValidationError, "description_digest"):
            prepare_review("groq", frozen_tasks()[0]["task_id"], {})
