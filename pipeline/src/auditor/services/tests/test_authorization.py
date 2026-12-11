import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from auditor.models.integrity import digest
from auditor.models.integrity import ValidationError
from auditor.models.context import ExecutionTrust
from auditor.services.authorization import require_reviewed_profile
from auditor.tests.fixtures import PROFILE_BLOB


from auditor.tests.fixtures import DEPLOYMENT
from auditor.tests.fixtures import IDENTITY
from auditor.tests.fixtures import ExecutionFixture
from auditor.tests.fixtures import EXPERIMENT
import copy
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from types import SimpleNamespace
from auditor.models.integrity import encode

from auditor.models.journal import initial_state


from auditor.tests.fixtures import REPOSITORY
from auditor.tests.fixtures import BRANCH
from auditor.tests.fixtures import ACTOR
from auditor.tests.rehearsal import simulate_batch
from copy import deepcopy


from auditor.services import authorization
from auditor.services import planning
from auditor.tests.fixtures import MOCK_EXPERIMENT

class TestRequireReviewedProfile(unittest.TestCase):
    def test_requires_external_profile_and_credential_review(self):
        experiment = EXPERIMENT
        require_reviewed_profile(experiment, DEPLOYMENT)
        for changes, error in (({"profile_blob": "0"*64}, "execution_profile_pin"),
                               ({"credential_ref": "OTHER_API_KEY"}, "execution_credential_binding")):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValidationError, error):
                require_reviewed_profile(experiment, replace(DEPLOYMENT, **changes))
        with self.assertRaisesRegex(ValidationError, "deployment_trust"):
            require_reviewed_profile(experiment, None)
        with self.assertRaisesRegex(ValidationError, "deployment_trust"):
            ExecutionTrust(Path("relative"), "a"*64, "b"*64, "SECRET")

    def test_rejects_modified_resolved_profile(self):
        from types import SimpleNamespace
        p = EXPERIMENT.profile
        v = p.validators[0]
        mutations = (
            ({"policy": replace(p.policy, spacing_seconds=p.policy.spacing_seconds+1)}, "execution_profile_binding"),
            ({"source_url": "https://example.invalid/changed"}, "execution_profile_binding"),
            ({"validators": (replace(v, provider=replace(v.provider,
                endpoint="https://example.invalid/changed")), *p.validators[1:])}, "execution_profile_binding"),
            ({"manifest_bytes": p.manifest_bytes+b" "}, "execution_profile_pin"),
            ({"source_rights_bytes": p.source_rights_bytes+b" "}, "profile_rights_digest"),
            ({"selected_tasks_bytes": b"[]"}, "execution_profile_binding"),
        )
        for changes, error in mutations:
            with self.subTest(changes=changes), self.assertRaisesRegex(ValidationError, error):
                require_reviewed_profile(SimpleNamespace(profile=replace(p, **changes)), DEPLOYMENT)


class TestPlanFromApproval(unittest.TestCase):
    def _setup_current_profile(self):
        from pathlib import Path
        from auditor.tests.profile_fixture import ProfileFixture

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = ProfileFixture(self.root)
        self.entry = self.fixture.entry
        self.experiment = self.fixture.experiment
        self.profile = self.experiment.profile

    def _setup_academic_live(self):
        self.fixture = ExecutionFixture()

    def test_binds_exact_profile_and_budget(self):
        self._setup_current_profile()
        from dataclasses import replace
        from auditor.models.integrity import encode
        from auditor.services.authorization import plan_from_approval
        from auditor.tests.fixtures import ExecutionFixture, IDENTITY
        fixture = ExecutionFixture()
        policy = self.profile.policy
        identity = replace(IDENTITY, actor="reviewer", workflow_id=1,
                           workflow_path=".github/workflows/test.yml")
        record = dict(fixture.approval, version=2, profile_blob=self.profile.profile_blob,
                      owner=identity.actor, requests=policy.max_requests,
                      reserved_tokens=policy.reserved_tokens, minute_tokens=policy.minute_tokens,
                      daily_tokens_available=policy.reserved_tokens,
                      daily_requests_available=policy.max_requests)
        kwargs = dict(identity=identity, experiment=self.experiment, now=fixture.now)
        plan = plan_from_approval(record, **kwargs)
        self.assertEqual(plan["attempts"], self.experiment.receipt_contexts()[1])
        self.assertEqual(plan["approval_ref"], "owner-approval-" + digest(encode(record)))
        self.assertEqual(plan["paid_budget"], 0)
        self.assertEqual(plan["provider_budgets"][policy.provider_id],
                         {"requests": policy.max_requests, "tokens": policy.reserved_tokens})
        unbound = dict(record, version=1)
        del unbound["profile_blob"]
        invalid = [unbound, dict(record, profile_blob="0"*64),
                   dict(record, paid_budget=1),
                   dict(record, reserved_tokens=policy.reserved_tokens+1),
                   dict(record, daily_requests_available=policy.max_requests-1),
                   dict(record, owner="other"), dict(record, rights_ref="offline-fixture")]
        for candidate in invalid:
            with self.subTest(candidate=candidate), self.assertRaises(ValidationError):
                plan_from_approval(candidate, **kwargs)
        other = replace(self.experiment, profile=replace(self.profile, profile_blob="f"*64))
        with self.assertRaisesRegex(ValidationError, "owner_approval_profile"):
            plan_from_approval(record, **dict(kwargs, experiment=other))
        with self.assertRaisesRegex(ValidationError, "owner_approval_window"):
            plan_from_approval(record, **dict(kwargs, now=record["expires_at"]))

    def test_rejects_missing_rights_and_budget(self):
        self._setup_academic_live()
        for k,v in (("rights_ref","not-authorized"),("paid_budget",1),("daily_tokens_available",self.fixture.approval["reserved_tokens"]-1),
                    ("daily_requests_available",self.fixture.approval["requests"]-1),("exclusive_account_window",False),
                    ("publish_normalized_results",False),("public_subset_only",False)):
            with self.subTest(k=k),self.assertRaises(ValidationError):
                authorization.plan_from_approval(dict(self.fixture.approval,**{k:v}),now=self.fixture.now, experiment=EXPERIMENT, identity=IDENTITY)
        with self.assertRaises(ValidationError):
            authorization.plan_from_approval(self.fixture.approval,now="2026-01-01T01:00:00+00:00", experiment=EXPERIMENT, identity=IDENTITY)
        self.assertEqual(self.fixture.plan["approval_ref"],"owner-approval-"+digest(encode(self.fixture.approval)))

    def test_requires_current_schema_and_exact_profile(self):
        self._setup_academic_live()
        from auditor.tests.fixtures import PROFILE_BLOB
        current = self.fixture.approval
        self.assertEqual((current["schema"], current["version"]), ("owner-approval", 2))
        self.assertEqual(current["profile_blob"], PROFILE_BLOB)
        self.assertEqual(authorization.plan_from_approval(current, now=self.fixture.now, experiment=EXPERIMENT, identity=IDENTITY), self.fixture.plan)
        for key in ("version", "profile_blob"):
            missing = dict(current)
            del missing[key]
            with self.assertRaisesRegex(ValidationError, "owner_approval"):
                authorization.plan_from_approval(missing, now=self.fixture.now, experiment=EXPERIMENT, identity=IDENTITY)
        invalid = [dict(current, schema="unknown"), dict(current, extra=True)]
        invalid += [dict(current, version=v) for v in (0, 1, 3, True, "2", None)]
        for record in invalid:
            with self.subTest(record=record), self.assertRaisesRegex(ValidationError, "owner_approval"):
                authorization.plan_from_approval(record, now=self.fixture.now, experiment=EXPERIMENT, identity=IDENTITY)
        with self.assertRaisesRegex(ValidationError, "owner_approval_profile"):
            authorization.plan_from_approval(dict(current, profile_blob="0"*64), now=self.fixture.now, experiment=EXPERIMENT, identity=IDENTITY)


class TestValidateMockGate(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p=[EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.validators()]
        self.plan=planning.build_plan(activation_id="fixture",approval_ref="mock",
            revision="a"*64,expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=self.p,reservations={p.identity["request_sha256"]:10000 for p in self.p},
            provider_budgets={"fixture-provider":{"requests":3,"tokens":30000}},rights_ref="mock", experiment=EXPERIMENT)
        self.sha="b"*64
        self.reservation="c"*64
        self.state=planning.reserve_batch(initial_state(),self.plan,self.p, experiment=MOCK_EXPERIMENT)
        self.event=dict(repository=REPOSITORY,ref=BRANCH,actor=ACTOR,event_name="push",
            run_attempt=1,before=self.plan["revision"],after=self.sha,run_id="123",
            message=authorization.activation_message(self.plan,self.reservation))
        self.args=dict(plan=self.plan,prepared=self.p,journal_snapshot=(self.reservation,self.state),
            reservation_commit=self.reservation,activation_sha=self.sha,event=self.event)
        self.path=Path(self.tmp.name)/"mock.sqlite3"

    def simulate(self,callback,**changes):
        return simulate_batch(**{**self.args,"ledger_path":self.path,"mock_transport":callback,**changes})

    def test_rejects_event_mismatch_before_transport(self):
        def forbidden(p):
            self.fail("unexpected transport")
        for k,v in [("actor","other"),("ref","refs/heads/dev"),("event_name","pull_request"),
                    ("run_attempt",2),("before","d"*64),("after","d"*64),
                    ("message","different"),("run_id","0"),("repository","other/repo")]:
            with self.assertRaises(ValidationError):
                self.simulate(forbidden,event=dict(self.event,**{k:v}))
            self.assertFalse(self.path.exists())

    def test_rejects_unreserved_or_tampered_plan(self):
        for changes in [dict(journal_snapshot=("d"*64,self.state)),
                        dict(journal_snapshot=(self.reservation,initial_state())),
                        dict(plan=dict(self.plan,approval_ref="other")),
                        dict(prepared=self.p[:-1])]:
            with self.assertRaises(ValidationError):
                authorization.validate_mock_gate(**dict(self.args,**changes), experiment=MOCK_EXPERIMENT, identity=IDENTITY)
        bad=copy.deepcopy(self.state)
        bad["batches"][0]["attempts"][0]["reserved_tokens"]+=1
        with self.assertRaisesRegex(ValidationError,"gate_reservation_binding"):
            authorization.validate_mock_gate(**dict(self.args,journal_snapshot=(self.reservation,bad)), experiment=MOCK_EXPERIMENT, identity=IDENTITY)

    def test_rejects_expired_approval(self):
        with self.assertRaisesRegex(ValidationError,"gate_expiry"):
            authorization.validate_mock_gate(**self.args,now="2099-01-01T00:00:00+00:00", experiment=MOCK_EXPERIMENT, identity=IDENTITY)


class TestVerifyClaimReadback(unittest.TestCase):
    def setUp(self):
        self.fixture = ExecutionFixture()

    def test_does_not_grant_execution_authority(self):
        result=self.fixture.check_claim_readback()
        self.assertIs(result["execution_authorized"],False)
        self.assertEqual(result["claim_commit"],self.fixture.head)
        self.assertEqual(result["state_sha256"],digest(encode(self.fixture.claimed)))

    def test_rejects_mismatched_run_or_activation(self):
        for key,value in (("run_id","124"),("activation_sha","f"*64),
                          ("plan_sha256","f"*64),("reservation_commit","f"*64)):
            with self.subTest(field=key),self.assertRaises(ValidationError):
                self.fixture.check_claim_readback(binding=dict(self.fixture.binding,**{key:value}))

    def test_rejects_wrong_nonce_and_head(self):
        with self.assertRaises(ValidationError):
            self.fixture.check_claim_readback(nonce="f"*64)
        with self.assertRaises(ValidationError):
            self.fixture.check_claim_readback(after=(self.fixture.binding["reservation_commit"],self.fixture.claimed))

    def test_rejects_changed_transition(self):
        altered=deepcopy(self.fixture.claimed)
        altered["batches"][0]["rights_ref"]="forged-rights"
        with self.assertRaises(ValidationError):
            self.fixture.check_claim_readback(after=(self.fixture.head,altered))
        with self.assertRaises(ValidationError):
            self.fixture.check_claim_readback(after=(self.fixture.head,self.fixture.reserved))

    def test_rejects_expired_or_future_claim(self):
        for now in ("2026-01-01T01:00:00+00:00","2026-01-01T00:01:59+00:00"):
            with self.subTest(now=now),self.assertRaises(ValidationError):
                self.fixture.check_claim_readback(now=now)


class TestBuildClaim(unittest.TestCase):
    def setUp(self):
        self.fixture = ExecutionFixture()

    def test_rejects_consumed_claim(self):

        with self.assertRaises(ValidationError):
            authorization.build_claim(self.fixture.claimed,binding=self.fixture.binding,nonce="f"*64,
                            now="2026-01-01T00:02:01+00:00", experiment=MOCK_EXPERIMENT)
