"""Wire compatibility with the reviewed pre-refactor request recipe."""
import json
import unittest
from auditor.models.integrity import encode, digest
from auditor.tests.fixtures import (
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
        from auditor.tests.fixtures import EXPERIMENT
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


from datetime import datetime, timedelta, timezone
from auditor.tests.fixtures import pilot_validators, historical_validators, baseline, compare, normalize, prepare_synthetic
from auditor.models.contracts import ValidationError
from auditor.tests.fixtures import validate_identity
from auditor.tests.fixtures import make_plan
from auditor.tests.fixtures import _curl_once
from auditor.tests.fixtures import envelope
from auditor.tests.fixtures import CurlFixture

class GroqPilotTests(unittest.TestCase):
    def test_new_cohort(self):
        ps=[prepare_synthetic(n) for n in pilot_validators()]
        self.assertEqual([p.validator.model.name for p in ps],["openai/gpt-oss-120b","qwen/qwen3.8-27b","openai/gpt-oss-20b"])
        self.assertEqual(len({p.identity["request_sha256"] for p in ps}),3)
        self.assertEqual(len({p.payload_sha256 for p in ps}),1)
        self.assertEqual(ps[0].validator,historical_validators()["groq"])
        for p in ps:
            b=json.loads(p.body)
            self.assertEqual(b["response_format"],baseline()[0]["response_format"])
            self.assertEqual(b["messages"],json.loads(ps[0].body)["messages"])
            self.assertEqual(b["reasoning_effort"],"low")
            self.assertEqual(b["max_completion_tokens"],1200)
            self.assertEqual(p.validator.provider.key_name,"GROQ_API_KEY")
            validate_identity(p.identity)
            self.assertEqual(_curl_once(p,"fixture-only",run=CurlFixture(p)),encode(envelope(p)))
        r=compare(ps,[normalize(p,encode(envelope(p))) for p in ps])
        self.assertTrue(r["relation_agreement"])
        self.assertIsNone(r["accepted_relation"])
        with self.assertRaisesRegex(ValidationError,"validator_set"):
            compare([*ps[:2],ps[0]],[])

    def test_shared_provider_budget(self):
        p,q=[prepare_synthetic(n) for n in ("groq_qwen","groq_oss20")]
        plan=make_plan(activation_id="groq-pilot-fixture",approval_ref="fixture",
            rights_ref="fixture",revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=[p,q],reservations={v.identity["request_sha256"]:6000 for v in (p,q)},
            provider_budgets={"groq":{"requests":2,"tokens":12000}})
        self.assertEqual(plan["provider_budgets"]["groq"],{"requests":2,"tokens":12000})
        with self.assertRaisesRegex(ValidationError,"provider_budget"):
            make_plan(activation_id="groq-pilot-fixture",approval_ref="fixture",
                rights_ref="fixture",revision="a"*64,expires_at=plan["expires_at"],
                prepared=[p,q],reservations={v.identity["request_sha256"]:6000 for v in (p,q)},
                provider_budgets={"groq":{"requests":2,"tokens":8000}})
