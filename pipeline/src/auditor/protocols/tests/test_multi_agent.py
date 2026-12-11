import copy
import json
import unittest
from dataclasses import replace

from auditor.tests.fixtures import pilot_validators, baseline, compare, frozen_tasks, normalize, prepare_review, prepare_synthetic, render_payload
from auditor.models.integrity import ValidationError
from auditor.models.integrity import digest, encode
from auditor.models.wire import failure

from auditor.tests.fixtures import DECISION, envelope, provider_wire_fixture

class MultiAgentTests(unittest.TestCase):
    def setUp(self):
        self.g, self.q, self.s = [prepare_synthetic(n) for n in pilot_validators()]
        self.all = [self.g, self.q, self.s]

    def test_shared_prompt_schema_and_pins(self):
        g, o = (json.loads(p.body) for p in (self.g, self.q))
        self.assertEqual(g["messages"], o["messages"])
        self.assertEqual(g["response_format"], o["response_format"])
        self.assertEqual(g["response_format"], baseline()[0]["response_format"])
        self.assertEqual(self.g.payload_sha256, self.q.payload_sha256)
        self.assertNotEqual(self.g.identity["request_sha256"], self.q.identity["request_sha256"])
        self.assertEqual(self.g.identity["request_sha256"], digest(self.g.body))
        self.assertFalse(g["stream"])
        self.assertEqual(g["reasoning_effort"], "low")
        self.assertEqual(o["reasoning_effort"], "low")
        self.assertEqual(o["max_completion_tokens"], 500)
        self.assertNotIn("provider", o)
        m = json.loads(self.s.body)
        self.assertEqual(m["messages"], g["messages"])
        self.assertEqual(m["response_format"], g["response_format"])
        self.assertEqual(m["max_completion_tokens"], o["max_completion_tokens"])
        self.assertEqual(self.s.validator.provider.id, self.q.validator.provider.id)
        self.assertNotEqual(self.s.validator.id, self.q.validator.id)
        self.assertNotEqual(self.s.validator.model.name, self.q.validator.model.name)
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
        for p in (provider_wire_fixture(self.q), provider_wire_fixture(self.s)):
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
        b = normalize(self.q, encode(envelope(self.q, dict(DECISION, relation="unrelated"))))
        c = normalize(self.s, encode(envelope(self.s)))
        result = compare(self.all, [a, b, c])
        self.assertFalse(result["relation_agreement"])
        self.assertEqual(sum(x["relation_agreement"] for x in result["pairwise"]), 1)
        self.assertIsNone(result["accepted_relation"])
        for records in ([a], [a, b], [a, failure(self.q, "unavailable")]):
            r = compare(self.all, records)
            self.assertIsNone(r["relation_agreement"])
            self.assertEqual(r["status"], "incomplete")
            self.assertIsNone(r["accepted_relation"])

    def test_incomparable_and_duplicate_receipts(self):
        a = normalize(self.g, encode(envelope(self.g)))
        with self.assertRaisesRegex(ValidationError, "incomparable_inputs"):
            compare([self.g, replace(self.q, payload_sha256="other"), self.s], [a])
        with self.assertRaisesRegex(ValidationError, "receipt_binding"):
            compare(self.all, [a, a])
        tampered = copy.deepcopy(a)
        tampered["identity"]["request_sha256"] = "other"
        with self.assertRaisesRegex(ValidationError, "receipt_binding"):
            compare(self.all, [tampered])
        with self.assertRaisesRegex(ValidationError, "unsupported_configuration"):
            prepare_synthetic("gemini")

    def test_same_provider_cannot_alias_models(self):
        a = normalize(self.q, encode(envelope(self.q)))
        b = normalize(self.s, encode(envelope(self.s)))
        self.assertEqual(compare(self.all, [a, b])["validators"]["validator-c"]["status"], "provisional")
        tampered = copy.deepcopy(a)
        tampered["identity"]["validator_id"] = self.s.validator.id
        with self.assertRaisesRegex(ValidationError, "receipt_binding"):
            compare(self.all, [tampered])
        with self.assertRaisesRegex(ValidationError, "validator_set"):
            compare([self.g, self.q, self.q], [])
        with self.assertRaisesRegex(ValidationError, "model_identity"):
            normalize(self.s, encode(envelope(self.q)))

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
        with self.assertRaisesRegex(ValidationError, "task_outside_experiment"):
            prepare_review("validator-a", "unknown", {})
        with self.assertRaisesRegex(ValidationError, "description_digest"):
            prepare_review("validator-a", frozen_tasks()[0]["task_id"], {})


class ProtocolIndependenceTests(unittest.TestCase):
    def test_other_inputs_and_variable_validator_cohort(self):
        from auditor.protocols import academic_alignment as method
        from auditor.models.catalog import Provider, Model, Validator
        from auditor.models.requests import PreparedRequest
        # Same codec, unrelated synthetic data, provider and protocol identity.
        def node(i, description):
            return {"id": i, "statement_code": i, "grades": "6",
                    "description_sha256": digest(description.encode())}
        schema = baseline()[0]["response_format"]["json_schema"]["schema"]
        provider = Provider("offline-provider", "https://example.invalid/chat", "FIXTURE_API_KEY", "chat-completions-reasoning-v1")
        decision = dict(DECISION, evidence_ids=["X", "Y"])
        for task_id, count in (("different-study-a", 2), ("different-study-b", 4)):
            task = {"task_id": task_id,
                    "washington": {"node": node("X", "first"), "ancestors_by_distance": []},
                    "virginia": {"node": node("Y", "second"), "ancestors_by_distance": []}}
            payload, primary, evidence = method.render_payload(task, {"X": "first", "Y": "second"})
            cohort = {}
            prepared = []
            for i in range(count):
                v = Validator("validator-" + str(i), Model("model-" + str(i), provider.id,
                    "fixture/model-" + str(i)), provider, "alignment-test-v1", 50, "low")
                cohort[v.id] = v
                prepared.append(PreparedRequest(v, task_id, "synthetic", "", "", "a"*64,
                    digest(encode(payload)), primary, evidence, encode({"model": v.model.name, "payload": payload})))
            records = [{"identity": p.identity, "status": "provisional", "decision": decision} for p in prepared]
            kwargs = dict(expected_validators=cohort, schema=schema, protocol_id="alignment-test-v1")
            result = method.compare(prepared, records, **kwargs)
            self.assertEqual(len(result["pairwise"]), count*(count-1)//2)
            self.assertTrue(result["relation_agreement"])
            self.assertIsNone(result["accepted_relation"])
            self.assertEqual(result["canonical_changes"], 0)
            self.assertEqual(method.compare(prepared, records[:-1], **kwargs)["status"], "incomplete")
            with self.assertRaisesRegex(ValidationError, "validator_set"):
                method.compare(prepared[:-1], records[:-1], **kwargs)
            with self.assertRaisesRegex(ValidationError, "receipt_binding"):
                method.compare(prepared, records + records[:1], **kwargs)
