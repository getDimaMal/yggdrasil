"""Deterministic wire encoding and pinned current-profile requests."""
import json
import unittest
from auditor.models.integrity import encode, digest
from auditor.tests.fixtures import (
    baseline, pilot_validators, prepare, prepare_synthetic, load_frozen_preparation,
    frozen_receipt_views, FIXTURE
)


class ReproducibilityTests(unittest.TestCase):
    def test_all_three_pilot_validators_preserve_request_bytes(self):
        proto, protocol_hash = baseline()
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
                    old.update(reasoning_effort="low", max_completion_tokens=validator.max_output)
                    p = prepare(ident, fixture.task_id, payload, fixture.primary_ids,
                                fixture.evidence_ids, scope)
                    self.assertEqual(p.body, encode(old))
                    self.assertEqual(p.identity["request_sha256"], digest(encode(old)))
                    self.assertEqual(p.identity["baseline_protocol_sha256"], protocol_hash)

    def test_all_twelve_pinned_request_identities_remain_bound(self):
        report = load_frozen_preparation()
        views, attempts = frozen_receipt_views()
        self.assertEqual((len(views), len(attempts)), (12, 12))
        for row in report["new_requests"]:
            p = views[row["request_sha256"]]
            self.assertEqual(p.identity["task_id"], row["task_id"])
            self.assertEqual(p.identity["validator_id"], row["validator"])
            self.assertEqual(p.identity["payload_sha256"], row["payload_sha256"])
        self.assertEqual(set(views), {r["request_sha256"] for r in FIXTURE.rows})


from datetime import datetime, timedelta, timezone
from auditor.tests.fixtures import pilot_validators, baseline, compare, normalize, prepare_synthetic
from auditor.models.contracts import ValidationError
from auditor.tests.fixtures import validate_identity
from auditor.tests.fixtures import make_plan
from auditor.tests.fixtures import _curl_once
from auditor.tests.fixtures import envelope
from auditor.tests.fixtures import CurlFixture

class ValidatorCohortTests(unittest.TestCase):
    def test_new_cohort(self):
        ps=[prepare_synthetic(n) for n in pilot_validators()]
        self.assertEqual([p.validator.model.name for p in ps],["fixture/validator-a","fixture/validator-b","fixture/validator-c"])
        self.assertEqual(len({p.identity["request_sha256"] for p in ps}),3)
        self.assertEqual(len({p.payload_sha256 for p in ps}),1)
        self.assertEqual(ps[0].validator,pilot_validators()["validator-a"])
        for p in ps:
            b=json.loads(p.body)
            self.assertEqual(b["response_format"],baseline()[0]["response_format"])
            self.assertEqual(b["messages"],json.loads(ps[0].body)["messages"])
            self.assertEqual(b["reasoning_effort"],"low")
            self.assertEqual(b["max_completion_tokens"],500)
            self.assertEqual(p.validator.provider.key_name,"FIXTURE_API_KEY")
            validate_identity(p.identity)
            self.assertEqual(_curl_once(p,"fixture-only",run=CurlFixture(p)),encode(envelope(p)))
        r=compare(ps,[normalize(p,encode(envelope(p))) for p in ps])
        self.assertTrue(r["relation_agreement"])
        self.assertIsNone(r["accepted_relation"])
        with self.assertRaisesRegex(ValidationError,"validator_set"):
            compare([*ps[:2],ps[0]],[])

    def test_shared_provider_budget(self):
        p,q=[prepare_synthetic(n) for n in ("validator-b","validator-c")]
        plan=make_plan(activation_id="cohort-fixture",approval_ref="fixture",
            rights_ref="fixture",revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=[p,q],reservations={v.identity["request_sha256"]:6000 for v in (p,q)},
            provider_budgets={"fixture-provider":{"requests":2,"tokens":12000}})
        self.assertEqual(plan["provider_budgets"]["fixture-provider"],{"requests":2,"tokens":12000})
        with self.assertRaisesRegex(ValidationError,"provider_budget"):
            make_plan(activation_id="cohort-fixture",approval_ref="fixture",
                rights_ref="fixture",revision="a"*64,expires_at=plan["expires_at"],
                prepared=[p,q],reservations={v.identity["request_sha256"]:6000 for v in (p,q)},
                provider_budgets={"fixture-provider":{"requests":2,"tokens":8000}})
