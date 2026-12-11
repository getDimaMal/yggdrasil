"""Wire compatibility with the reviewed pre-refactor request recipe."""
import json
import unittest
from auditor.models.integrity import encode, digest
from auditor.tests.support.experiment import (
    baseline, historical_validators, prepare, prepare_synthetic, load_frozen_preparation,
    frozen_receipt_views, BASE
)


class ReproducibilityTests(unittest.TestCase):
    def test_all_three_historical_validators_preserve_request_bytes(self):
        proto, protocol_hash = baseline()
        validators = historical_validators()
        self.assertEqual(tuple(validators), ("groq", "groq_qwen", "groq_oss20"))
        for ident, validator in validators.items():
            fixture = prepare_synthetic(ident)
            payload = json.loads(json.loads(fixture.body)["messages"][1]["content"])
            for scope in ("synthetic", "frozen_wa_va"):
                with self.subTest(validator=ident, scope=scope):
                    old = {"model": validator.model.name, "messages": [
                        {"role": "system", "content": proto["system_instructions"]},
                        {"role": "user", "content": encode(payload).decode()}],
                        "stream": False, "response_format": proto["response_format"]}
                    self.assertEqual(validator.provider.id, "groq")
                    old.update(reasoning_effort="low", max_completion_tokens=validator.max_output)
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


    def test_archived_owner_plan_hash_is_preserved(self):
        # Actual archived activation metadata (not a new authorization).
        # Source: b0298aa8ede1b834fe469cb44ea92b8fd3ca7956c7eab374f35770962ede5202
        from auditor.services.research import reconstruct_historical_approval_plan
        from auditor.tests.support.experiment import EXPERIMENT
        approval = {
            "account_ref": "owner-confirmed-free-quota-exclusive-20261210",
            "activation_id": "ygg046-academic-20261210-150500",
            "approved_at": "2026-12-10T15:05:00+00:00",
            "daily_requests_available": 8, "daily_tokens_available": 43362,
            "environment_ref": "owner-confirmed-ai-auditor-20261210",
            "exclusive_account_window": True, "expires_at": "2026-12-10T16:05:00+00:00",
            "minute_tokens": 8000, "owner": "getDimaMal", "paid_budget": 0,
            "public_subset_only": True, "publish_normalized_results": True,
            "requests": 8, "reserved_tokens": 43362,
            "revision": "480c2398fa34c4086ac12ebe74cb995720757e67c2b11041d1650edfc31b0544",
            "rights_ref": "cc-by-35-descriptors-owner-approved-20261210",
            "schema": "yggdrasil-ygg046-owner-approval-v1",
        }
        plan = reconstruct_historical_approval_plan(approval, experiment=EXPERIMENT,
                                                  now="2026-12-10T15:06:00+00:00")
        self.assertEqual(digest(encode(plan)),
            "6fea96a77454d4a72153a27d1e5a266e19e23ab1f48dfd07d8c8e6fad46919cb")
        self.assertEqual(len(plan["attempts"]), 8)
