import copy
import unittest
from dataclasses import replace

from features.auditor.auditor_utils import ValidationError, digest, encode
from features.auditor.models.wire_protocol import build_failure
from features.auditor.protocols import academic_alignment
from features.auditor.tests.fixtures import DECISION, EXPERIMENT, envelope


class TestCompare(unittest.TestCase):
    def _setup_multi_agent(self):
        self.g, self.q, self.s = [
            EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()
        ]
        self.all = [self.g, self.q, self.s]

    def test_agreement_never_accepts(self):
        self._setup_multi_agent()
        records = [EXPERIMENT.normalize(p, encode(envelope(p))) for p in self.all]
        result = EXPERIMENT.compare(self.all, records)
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
        a = EXPERIMENT.normalize(self.g, encode(envelope(self.g)))
        b = EXPERIMENT.normalize(
            self.q, encode(envelope(self.q, dict(DECISION, relation="unrelated")))
        )
        c = EXPERIMENT.normalize(self.s, encode(envelope(self.s)))
        result = EXPERIMENT.compare(self.all, [a, b, c])
        self.assertFalse(result["relation_agreement"])
        self.assertEqual(sum(x["relation_agreement"] for x in result["pairwise"]), 1)
        self.assertIsNone(result["accepted_relation"])
        for records in ([a], [a, b], [a, build_failure(self.q, "unavailable")]):
            r = EXPERIMENT.compare(self.all, records)
            self.assertIsNone(r["relation_agreement"])
            self.assertEqual(r["status"], "incomplete")
            self.assertIsNone(r["accepted_relation"])

    def test_rejects_incomparable_and_duplicate_receipts(self):
        self._setup_multi_agent()
        a = EXPERIMENT.normalize(self.g, encode(envelope(self.g)))
        with self.assertRaisesRegex(ValidationError, "incomparable_inputs"):
            EXPERIMENT.compare([self.g, replace(self.q, payload_sha256="other"), self.s], [a])
        with self.assertRaisesRegex(ValidationError, "receipt_binding"):
            EXPERIMENT.compare(self.all, [a, a])
        tampered = copy.deepcopy(a)
        tampered["identity"]["request_sha256"] = "other"
        with self.assertRaisesRegex(ValidationError, "receipt_binding"):
            EXPERIMENT.compare(self.all, [tampered])
        with self.assertRaisesRegex(ValidationError, "unsupported_configuration"):
            EXPERIMENT.prepare_synthetic("gemini")

    def test_rejects_model_aliasing(self):
        self._setup_multi_agent()
        a = EXPERIMENT.normalize(self.q, encode(envelope(self.q)))
        b = EXPERIMENT.normalize(self.s, encode(envelope(self.s)))
        self.assertEqual(
            EXPERIMENT.compare(self.all, [a, b])["validators"]["validator-c"]["status"],
            "provisional",
        )
        tampered = copy.deepcopy(a)
        tampered["identity"]["validator_id"] = self.s.validator.id
        with self.assertRaisesRegex(ValidationError, "receipt_binding"):
            EXPERIMENT.compare(self.all, [tampered])
        with self.assertRaisesRegex(ValidationError, "validator_set"):
            EXPERIMENT.compare([self.g, self.q, self.q], [])
        with self.assertRaisesRegex(ValidationError, "model_identity"):
            EXPERIMENT.normalize(self.s, encode(envelope(self.q)))

    def test_supports_variable_validator_cohort_and_inputs(self):
        from features.auditor.models.catalog_model import Model, Provider, Validator
        from features.auditor.models.request_model import PreparedRequest
        from features.auditor.protocols import academic_alignment as method

        # Same codec, unrelated synthetic data, provider and protocol identity.
        def node(i, description):
            return {
                "id": i,
                "statement_code": i,
                "grades": "6",
                "description_sha256": digest(description.encode()),
            }

        schema = EXPERIMENT.get_protocol()[0]["response_format"]["json_schema"]["schema"]
        provider = Provider(
            "offline-provider",
            "https://example.invalid/chat",
            "FIXTURE_API_KEY",
            "chat-completions-reasoning-v1",
        )
        decision = dict(DECISION, evidence_ids=["X", "Y"])
        for task_id, count in (("different-study-a", 2), ("different-study-b", 4)):
            task = {
                "task_id": task_id,
                "left": {"node": node("X", "first"), "ancestors_by_distance": []},
                "right": {"node": node("Y", "second"), "ancestors_by_distance": []},
            }
            payload, primary, evidence = method.render_payload(task, {"X": "first", "Y": "second"})
            cohort = {}
            prepared = []
            for i in range(count):
                v = Validator(
                    "validator-" + str(i),
                    Model("model-" + str(i), provider.id, "fixture/model-" + str(i)),
                    provider,
                    "alignment-test-v1",
                    50,
                    "low",
                )
                cohort[v.id] = v
                prepared.append(
                    PreparedRequest(
                        v,
                        task_id,
                        "synthetic",
                        "",
                        "",
                        "a" * 64,
                        digest(encode(payload)),
                        primary,
                        evidence,
                        encode({"model": v.model.name, "payload": payload}),
                    )
                )
            records = [
                {"identity": p.identity, "status": "provisional", "decision": decision}
                for p in prepared
            ]
            kwargs = dict(
                expected_validators=cohort, schema=schema, protocol_id="alignment-test-v1"
            )
            result = method.compare(prepared, records, **kwargs)
            self.assertEqual(len(result["pairwise"]), count * (count - 1) // 2)
            self.assertTrue(result["relation_agreement"])
            self.assertIsNone(result["accepted_relation"])
            self.assertEqual(result["canonical_changes"], 0)
            self.assertEqual(
                method.compare(prepared, records[:-1], **kwargs)["status"], "incomplete"
            )
            with self.assertRaisesRegex(ValidationError, "validator_set"):
                method.compare(prepared[:-1], records[:-1], **kwargs)
            with self.assertRaisesRegex(ValidationError, "receipt_binding"):
                method.compare(prepared, records + records[:1], **kwargs)


class TestRenderPayload(unittest.TestCase):
    def test_binds_context_and_rejects_invalid_descriptions(self):
        def node(i, text):
            return {
                "id": i,
                "statement_code": i,
                "grades": "2",
                "description_sha256": digest(text.encode()),
            }

        task = {
            "left": {"node": node("A", "first"), "ancestors_by_distance": [[node("C", "context")]]},
            "right": {"node": node("B", "second"), "ancestors_by_distance": []},
        }
        descriptions = {"A": " first ", "B": "second", "C": "context"}
        payload, primary, evidence = academic_alignment.render_payload(task, descriptions)
        self.assertEqual(primary, ("A", "B"))
        self.assertEqual(evidence, ("A", "B", "C"))
        self.assertEqual(payload["left"]["ancestors_by_distance"][0][0]["description"], "context")
        with self.assertRaisesRegex(ValidationError, "description_digest"):
            academic_alignment.render_payload(task, {"A": "first", "B": "second"})
        with self.assertRaisesRegex(ValidationError, "unexpected_description_id"):
            academic_alignment.render_payload(task, dict(descriptions, D="extra"))


class TestBuildTask(unittest.TestCase):
    def test_is_ordered_deterministic_and_source_independent(self):
        def context(ident, framework):
            return {"node": {"id": ident, "framework_id": framework}, "ancestors_by_distance": []}

        for a, b in (("europe", "china"), ("russia", "america")):
            left, right = context(a, a), context(b, b)
            task = academic_alignment.build_task(left, right)
            self.assertEqual(task, academic_alignment.build_task(copy.deepcopy(left), right))
            self.assertEqual(set(task), {"task_id", "left", "right"})
            self.assertNotEqual(
                task["task_id"], academic_alignment.build_task(right, left)["task_id"]
            )
            self.assertNotEqual(
                task["task_id"],
                academic_alignment.build_task(
                    dict(left, ancestors_by_distance=[[{"id": "ancestor"}]]), right
                )["task_id"],
            )
            self.assertEqual(academic_alignment.get_evidence_ids(task)[0], (a, b))
            with self.assertRaisesRegex(ValidationError, "alignment_task"):
                academic_alignment.build_task(left, left)

    def test_rejects_legacy_or_mixed_task_shape(self):
        task = EXPERIMENT.get_tasks()[0]
        for invalid in (
            {"washington": task["left"], "virginia": task["right"]},
            dict(task, washington=task["left"]),
            dict(task, right=None),
        ):
            with (
                self.subTest(invalid=invalid),
                self.assertRaisesRegex(ValidationError, "alignment_task"),
            ):
                academic_alignment.render_payload(invalid, {})


class TestValidateProtocol(unittest.TestCase):
    def test_rejects_incompatible_scientific_contract(self):
        proto = EXPERIMENT.get_protocol()[0]
        academic_alignment.validate_protocol(proto)
        for changes in (
            {"version": 1},
            {"version": True},
            {"protocol_id": "different-method"},
            {"payload": {"sides": ["right", "left"]}},
        ):
            with (
                self.subTest(changes=changes),
                self.assertRaisesRegex(ValidationError, "alignment_protocol"),
            ):
                academic_alignment.validate_protocol(dict(proto, **changes))
        bad = copy.deepcopy(proto)
        bad["response_format"]["json_schema"]["schema"]["properties"]["relation"]["enum"][1] = (
            "wa_broader"
        )
        with self.assertRaisesRegex(ValidationError, "alignment_protocol"):
            academic_alignment.validate_protocol(bad)

    def test_accepts_directional_labels_but_rejects_legacy_labels(self):
        prepared = EXPERIMENT.prepare_synthetic("validator-a")
        for label in ("left_broader", "left_narrower"):
            decision = dict(DECISION, relation=label)
            self.assertEqual(EXPERIMENT.validate_decision(prepared, decision), decision)
        with self.assertRaisesRegex(ValidationError, "response_label"):
            EXPERIMENT.validate_decision(prepared, dict(DECISION, relation="wa_broader"))
        bad = dict(DECISION)
        bad["wa_components"] = bad.pop("left_components")
        with self.assertRaisesRegex(ValidationError, "response_schema"):
            EXPERIMENT.validate_decision(prepared, bad)
