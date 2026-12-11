import json
import unittest
from auditor.models.integrity import encode
from auditor.models.integrity import digest
from auditor.tests.fixtures import protocol
from auditor.tests.fixtures import pilot_validators
from auditor.tests.fixtures import prepare
from auditor.tests.fixtures import prepare_synthetic
from auditor.tests.fixtures import validate_plan
from auditor.tests.fixtures import receipt_contexts
from auditor.tests.fixtures import FIXTURE


class TestReproducibility(unittest.TestCase):
    def test_preserves_request_bytes_for_all_validators(self):
        proto, protocol_hash = protocol()
        validators = pilot_validators()
        self.assertEqual(tuple(validators), ("validator-a", "validator-b", "validator-c"))
        for ident, validator in validators.items():
            fixture = prepare_synthetic(ident)
            payload = json.loads(json.loads(fixture.body)["messages"][1]["content"])
            for scope in ("synthetic", "fixture_alignment"):
                with self.subTest(validator=ident, scope=scope):
                    old = {"model": validator.model.name, "messages": [
                        {"role": "system", "content": proto["system_instructions"]},
                        {"role": "user", "content": encode(payload).decode()}],
                        "stream": False, "response_format": proto["response_format"]}
                    self.assertEqual(validator.provider.id, "fixture-provider")
                    old.update(reasoning_effort="low", max_completion_tokens=validator.max_output_tokens)
                    p = prepare(ident, fixture.task_id, payload, fixture.primary_ids,
                                fixture.evidence_ids, scope)
                    self.assertEqual(p.body, encode(old))
                    self.assertEqual(p.identity["request_sha256"], digest(encode(old)))
                    self.assertEqual(p.identity["protocol_sha256"], protocol_hash)

    def test_binds_all_twelve_pinned_request_identities(self):
        report = validate_plan()
        views, attempts = receipt_contexts()
        self.assertEqual((len(views), len(attempts)), (12, 12))
        for row in report["requests"]:
            p = views[row["request_sha256"]]
            self.assertEqual(p.identity["task_id"], row["task_id"])
            self.assertEqual(p.identity["validator_id"], row["validator"])
            self.assertEqual(p.identity["payload_sha256"], row["payload_sha256"])
        self.assertEqual(set(views), {r["request_sha256"] for r in FIXTURE.rows})
