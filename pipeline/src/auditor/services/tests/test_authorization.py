from copy import deepcopy
import unittest
from auditor.tests.fixtures import plan_from_approval
from auditor.models.integrity import ValidationError
from auditor.models.integrity import digest, encode
from auditor.tests.fixtures import AcademicLiveFixture

class AcademicLiveTests(unittest.TestCase):
    def setUp(self):
        self.fixture = AcademicLiveFixture()

    def test_approval_rejects_missing_rights_and_budget(self):
        for k,v in (("rights_ref","not-authorized"),("paid_budget",1),("daily_tokens_available",self.fixture.approval["reserved_tokens"]-1),
                    ("daily_requests_available",self.fixture.approval["requests"]-1),("exclusive_account_window",False),
                    ("publish_normalized_results",False),("public_subset_only",False)):
            with self.subTest(k=k),self.assertRaises(ValidationError):
                plan_from_approval(dict(self.fixture.approval,**{k:v}),now=self.fixture.now)
        with self.assertRaises(ValidationError):
            plan_from_approval(self.fixture.approval,now="2026-01-01T01:00:00+00:00")
        self.assertEqual(self.fixture.plan["approval_ref"],"owner-approval-"+digest(encode(self.fixture.approval)))
    def test_approval_requires_current_schema_and_exact_profile(self):
        from auditor.tests.fixtures import PROFILE_BLOB
        current = self.fixture.approval
        self.assertEqual((current["schema"], current["version"]), ("owner-approval", 2))
        self.assertEqual(current["profile_blob"], PROFILE_BLOB)
        self.assertEqual(plan_from_approval(current, now=self.fixture.now), self.fixture.plan)
        for key in ("version", "profile_blob"):
            missing = dict(current)
            del missing[key]
            with self.assertRaisesRegex(ValidationError, "owner_approval"):
                plan_from_approval(missing, now=self.fixture.now)
        invalid = [dict(current, schema="unknown"), dict(current, extra=True)]
        invalid += [dict(current, version=v) for v in (0, 1, 3, True, "2", None)]
        for record in invalid:
            with self.subTest(record=record), self.assertRaisesRegex(ValidationError, "owner_approval"):
                plan_from_approval(record, now=self.fixture.now)
        with self.assertRaisesRegex(ValidationError, "owner_approval_profile"):
            plan_from_approval(dict(current, profile_blob="0"*64), now=self.fixture.now)

    def test_verified_claim_readback_is_not_execution_authority(self):
        result=self.fixture.check_claim_readback()
        self.assertIs(result["execution_authorized"],False)
        self.assertEqual(result["claim_commit"],self.fixture.head)
        self.assertEqual(result["state_sha256"],digest(encode(self.fixture.claimed)))

    def test_claim_readback_rejects_mismatched_run_or_activation(self):
        for key,value in (("run_id","124"),("activation_sha","f"*64),
                          ("plan_sha256","f"*64),("reservation_commit","f"*64)):
            with self.subTest(field=key),self.assertRaises(ValidationError):
                self.fixture.check_claim_readback(binding=dict(self.fixture.binding,**{key:value}))

    def test_claim_readback_rejects_wrong_nonce_and_head(self):
        with self.assertRaises(ValidationError):
            self.fixture.check_claim_readback(nonce="f"*64)
        with self.assertRaises(ValidationError):
            self.fixture.check_claim_readback(after=(self.fixture.binding["reservation_commit"],self.fixture.claimed))

    def test_claim_readback_rejects_changed_transition(self):
        altered=deepcopy(self.fixture.claimed)
        altered["batches"][0]["rights_ref"]="forged-rights"
        with self.assertRaises(ValidationError):
            self.fixture.check_claim_readback(after=(self.fixture.head,altered))
        with self.assertRaises(ValidationError):
            self.fixture.check_claim_readback(after=(self.fixture.head,self.fixture.reserved))

    def test_claim_readback_rejects_expired_or_future_claim(self):
        for now in ("2026-01-01T01:00:00+00:00","2026-01-01T00:01:59+00:00"):
            with self.subTest(now=now),self.assertRaises(ValidationError):
                self.fixture.check_claim_readback(now=now)

    def test_claim_cannot_be_consumed_twice(self):
        from auditor.tests.fixtures import candidate_claim
        with self.assertRaises(ValidationError):
            candidate_claim(self.fixture.claimed,binding=self.fixture.binding,nonce="f"*64,
                            now="2026-01-01T00:02:01+00:00")

