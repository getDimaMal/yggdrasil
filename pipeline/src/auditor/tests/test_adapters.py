import copy
import json
import unittest
from dataclasses import replace

from auditor.protocols.wa_va_multi_agent_v1 import legacy_validators, baseline, compare, frozen_tasks, normalize, prepare_review, prepare_synthetic, render_payload
from auditor.models.contracts import ValidationError
from auditor.models.integrity import digest, encode
from auditor.models.wire import failure

DECISION = {"relation": "equivalent", "grade_comparison": "same_or_overlapping",
            "rationale": "Both require integer addition.", "wa_components": ["addition"],
            "va_components": ["addition"], "evidence_ids": ["A", "B"]}

def envelope(p, decision=None):
    return {"model": p.validator.model.name, "choices": [{"finish_reason": "stop",
            "message": {"content": json.dumps(DECISION if decision is None else decision)}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30,
                      **({"cost": 0} if p.validator.provider.id == "openrouter" else {})}}

class MultiAgentTests(unittest.TestCase):
    def setUp(self):
        self.g, self.o, self.m = [prepare_synthetic(n) for n in legacy_validators()]
        self.all = [self.g, self.o, self.m]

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
        m = json.loads(self.m.body)
        self.assertEqual(m["messages"], g["messages"])
        self.assertEqual(m["response_format"], g["response_format"])
        self.assertEqual(m["provider"], o["provider"])
        self.assertEqual(self.m.validator.provider.id, self.o.validator.provider.id)
        self.assertNotEqual(self.m.validator.id, self.o.validator.id)
        self.assertNotEqual(self.m.validator.model.name, self.o.validator.model.name)
        self.assertEqual(len({p.identity["request_sha256"] for p in self.all}), 3)
        self.assertEqual(len({p.payload_sha256 for p in self.all}), 1)
        self.assertNotIn("Add two integers", repr(self.g))

    def test_normalization_and_provenance(self):
        for p in self.all:
            raw = encode(envelope(p))
            r = normalize(p, raw)
            self.assertEqual(r["identity"], p.identity)
            self.assertEqual(r["response_sha256"], digest(raw))
            self.assertEqual(r["decision"], DECISION)
            self.assertEqual(r["status"], "provisional")
            self.assertNotIn("choices", r)

    def test_response_rejections(self):
        for p in self.all:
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
        for p in (self.o, self.m):
            for cost in (None, 0.01, False):
                e = envelope(p)
                e["usage"]["cost"] = cost
                with self.assertRaisesRegex(ValidationError, "zero_cost"):
                    normalize(p, encode(e))

    def test_agreement_never_accepts(self):
        records = [normalize(p, encode(envelope(p))) for p in self.all]
        result = compare(self.all, records)
        self.assertTrue(result["relation_agreement"])
        self.assertTrue(result["grade_agreement"])
        self.assertEqual(len(result["validators"]), 3)
        self.assertEqual(len(result["pairwise"]), 3)
        self.assertTrue(all(x["relation_agreement"] for x in result["pairwise"]))
        self.assertIsNone(result["accepted_relation"])
        self.assertEqual(result["canonical_changes"], 0)
        self.assertEqual(result["status"], "pending_independent_review")

    def test_disagreement_and_missing(self):
        a = normalize(self.g, encode(envelope(self.g)))
        b = normalize(self.o, encode(envelope(self.o, dict(DECISION, relation="unrelated"))))
        c = normalize(self.m, encode(envelope(self.m)))
        result = compare(self.all, [a, b, c])
        self.assertFalse(result["relation_agreement"])
        self.assertEqual(sum(x["relation_agreement"] for x in result["pairwise"]), 1)
        self.assertIsNone(result["accepted_relation"])
        for records in ([a], [a, b], [a, failure(self.o, "unavailable")]):
            r = compare(self.all, records)
            self.assertIsNone(r["relation_agreement"])
            self.assertEqual(r["status"], "incomplete")
            self.assertIsNone(r["accepted_relation"])

    def test_incomparable_and_duplicate_receipts(self):
        a = normalize(self.g, encode(envelope(self.g)))
        with self.assertRaisesRegex(ValidationError, "incomparable_inputs"):
            compare([self.g, replace(self.o, payload_sha256="other"), self.m], [a])
        with self.assertRaisesRegex(ValidationError, "receipt_binding"):
            compare(self.all, [a, a])
        tampered = copy.deepcopy(a)
        tampered["identity"]["request_sha256"] = "other"
        with self.assertRaisesRegex(ValidationError, "receipt_binding"):
            compare(self.all, [tampered])
        with self.assertRaisesRegex(ValidationError, "unsupported_configuration"):
            prepare_synthetic("gemini")

    def test_same_provider_cannot_alias_models(self):
        a = normalize(self.o, encode(envelope(self.o)))
        b = normalize(self.m, encode(envelope(self.m)))
        self.assertEqual(compare(self.all, [a, b])["validators"]["openrouter_muse"]["status"], "provisional")
        tampered = copy.deepcopy(a)
        tampered["identity"]["validator_id"] = self.m.validator.id
        with self.assertRaisesRegex(ValidationError, "receipt_binding"):
            compare(self.all, [tampered])
        with self.assertRaisesRegex(ValidationError, "validator_set"):
            compare([self.g, self.o, self.o], [])
        with self.assertRaisesRegex(ValidationError, "model_identity"):
            normalize(self.m, encode(envelope(self.o)))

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
