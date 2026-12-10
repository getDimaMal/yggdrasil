"""Wire compatibility with the reviewed pre-refactor request recipe."""
import json
import unittest
from auditor.models.integrity import encode, digest
from auditor.protocols.wa_va_multi_agent_v1 import (
    baseline, historical_validators, prepare, prepare_synthetic, load_frozen_preparation,
    frozen_receipt_views, BASE
)


class ReproducibilityTests(unittest.TestCase):
    def test_all_five_historical_validators_preserve_request_bytes(self):
        proto, protocol_hash = baseline()
        for ident, validator in historical_validators().items():
            fixture = prepare_synthetic(ident)
            payload = json.loads(json.loads(fixture.body)["messages"][1]["content"])
            for scope in ("synthetic", "frozen_wa_va"):
                with self.subTest(validator=ident, scope=scope):
                    old = {"model": validator.model.name, "messages": [
                        {"role": "system", "content": proto["system_instructions"]},
                        {"role": "user", "content": encode(payload).decode()}],
                        "stream": False, "response_format": proto["response_format"]}
                    if validator.provider.id == "groq":
                        old.update(reasoning_effort="low", max_completion_tokens=validator.max_output)
                    else:
                        old.update(max_tokens=validator.max_output, provider={
                            "allow_fallbacks": False, "require_parameters": True,
                            "max_price": {"prompt": 0, "completion": 0, "request": 0}})
                        if scope == "frozen_wa_va":
                            old["provider"].update(data_collection="deny", zdr=True)
                    p = prepare(ident, fixture.task_id, payload, fixture.primary_ids,
                                fixture.evidence_ids, scope)
                    self.assertEqual(p.body, encode(old))
                    self.assertEqual(p.identity["request_sha256"], digest(encode(old)))
                    self.assertEqual(p.identity["baseline_protocol_sha256"], protocol_hash)

    def test_all_twelve_pinned_request_identities_remain_bound(self):
        report = load_frozen_preparation()
        views, attempts = frozen_receipt_views()
        old = json.loads((BASE / "ai/wa_va_groq_pilot_v1.json").read_bytes())
        original = {a["task_id"]: a["request_sha256"] for a in old["attempts"]}
        hashes = set()
        for task in report["tasks"]:
            self.assertEqual(task["requests"][0]["request_sha256"], original[task["task_id"]])
            for row in task["requests"]:
                hashes.add(row["request_sha256"])
                if row["validator"] != "groq":
                    p = views[row["request_sha256"]]
                    self.assertEqual(p.identity["task_id"], task["task_id"])
                    self.assertEqual(p.identity["validator_id"], row["validator"])
                    self.assertEqual(p.identity["payload_sha256"], task["payload_sha256"])
        self.assertEqual(len(hashes), 12)
        self.assertEqual(len(attempts), 8)
