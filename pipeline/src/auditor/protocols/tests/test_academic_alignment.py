import copy
import unittest
from dataclasses import replace
from auditor.tests.fixtures import pilot_validators
from auditor.tests.fixtures import protocol
from auditor.tests.fixtures import compare
from auditor.tests.fixtures import normalize
from auditor.tests.fixtures import prepare_synthetic
from auditor.tests.fixtures import render_payload
from auditor.models.integrity import ValidationError
from auditor.models.integrity import digest
from auditor.models.integrity import encode
from auditor.models.wire import failure
from auditor.tests.fixtures import DECISION
from auditor.tests.fixtures import envelope


class TestCompare(unittest.TestCase):
    def _setup_multi_agent(self):
        self.g, self.q, self.s = [prepare_synthetic(n) for n in pilot_validators()]
        self.all = [self.g, self.q, self.s]

    def test_agreement_never_accepts(self):
        self._setup_multi_agent()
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

    def test_handles_disagreement_and_missing_receipts(self):
        self._setup_multi_agent()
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

    def test_rejects_incomparable_and_duplicate_receipts(self):
        self._setup_multi_agent()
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

    def test_rejects_model_aliasing(self):
        self._setup_multi_agent()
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

    def test_supports_variable_validator_cohort_and_inputs(self):
        from auditor.protocols import academic_alignment as method
        from auditor.models.catalog import Provider, Model, Validator
        from auditor.models.requests import PreparedRequest
        # Same codec, unrelated synthetic data, provider and protocol identity.
        def node(i, description):
            return {"id": i, "statement_code": i, "grades": "6",
                    "description_sha256": digest(description.encode())}
        schema = protocol()[0]["response_format"]["json_schema"]["schema"]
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


class TestRenderPayload(unittest.TestCase):
    def test_binds_context_and_rejects_invalid_descriptions(self):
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
