from copy import deepcopy
import unittest
from auditor.tests.support.deployment import plan_from_approval
from auditor.models.contracts import ValidationError
from auditor.models.integrity import digest, encode
from auditor.tests.support.academic_live import AcademicLiveFixture

class AcademicLiveTests(unittest.TestCase):
    def setUp(self):
        self.fixture = AcademicLiveFixture()

    def test_approval_rejects_missing_rights_and_budget(self):
        for k,v in (("rights_ref","not-authorized"),("paid_budget",1),("daily_tokens_available",43361),
                    ("daily_requests_available",7),("exclusive_account_window",False),
                    ("publish_normalized_results",False),("public_subset_only",False)):
            with self.subTest(k=k),self.assertRaises(ValidationError):
                plan_from_approval(dict(self.fixture.approval,**{k:v}),now=self.fixture.now)
        with self.assertRaises(ValidationError):
            plan_from_approval(self.fixture.approval,now="2026-01-01T01:00:00+00:00")
        self.assertEqual(self.fixture.plan["approval_ref"],"owner-approval-"+digest(encode(self.fixture.approval)))
    def test_approval_schema_version_and_legacy_hash(self):
        from auditor.services.research import reconstruct_historical_approval_plan
        from auditor.tests.support.experiment import EXPERIMENT
        current = self.fixture.approval
        self.assertEqual(current["schema"], "owner-approval")
        self.assertEqual(current["version"], 1)
        legacy = dict(current, schema="yggdrasil-ygg046-owner-approval-v1")
        del legacy["version"]
        original = deepcopy(legacy)
        plan = reconstruct_historical_approval_plan(legacy, experiment=EXPERIMENT,
                                                     now=self.fixture.now)
        self.assertEqual(legacy, original)
        self.assertEqual(plan["approval_ref"], "owner-approval-" + digest(encode(original)))
        self.assertNotEqual(plan_from_approval(current, now=self.fixture.now)["approval_ref"],
                            plan["approval_ref"])
        # Legacy metadata is not accepted by the live approval boundary.
        with self.assertRaisesRegex(ValidationError, "owner_approval"):
            plan_from_approval(legacy, now=self.fixture.now)
        for record in (current, dict(legacy, version=1), dict(legacy, extra=True)):
            with self.assertRaisesRegex(ValidationError, "historical_owner_approval"):
                reconstruct_historical_approval_plan(record, experiment=EXPERIMENT,
                                                    now=self.fixture.now)
        with self.assertRaises(ValidationError):
            reconstruct_historical_approval_plan(dict(legacy, paid_budget=1),
                                                experiment=EXPERIMENT, now=self.fixture.now)
        missing = dict(current)
        del missing["version"]
        invalid = [missing, dict(legacy, version=1), dict(current, schema="unknown"),
                   dict(current, extra=True)]
        invalid += [dict(current, version=v) for v in (0, 2, True, "1", None)]
        for record in invalid:
            with self.subTest(record=record), self.assertRaisesRegex(ValidationError, "owner_approval"):
                plan_from_approval(record, now=self.fixture.now)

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
        from auditor.tests.support.experiment import candidate_claim
        with self.assertRaises(ValidationError):
            candidate_claim(self.fixture.claimed,binding=self.fixture.binding,nonce="f"*64,
                            now="2026-01-01T00:02:01+00:00")

