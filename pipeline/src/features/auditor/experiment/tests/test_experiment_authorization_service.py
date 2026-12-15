import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from features.auditor.auditor_utils import ValidationError, digest, encode
from features.auditor.experiment import build_activation_message, require_reviewed_profile
from features.auditor.journal import create_initial_state
from features.auditor.models.infrastructure_model import ExecutionTrust
from features.auditor.tests.fixtures import (
    DEPLOYMENT,
    EXPERIMENT,
    IDENTITY,
    PROFILE_BLOB,
    ExecutionFixture,
)
from pipeline_composition import compose_authorization


class TestRequireReviewedProfile(unittest.TestCase):
    def test_requires_external_profile_and_credential_review(self):
        experiment = EXPERIMENT
        require_reviewed_profile(experiment, DEPLOYMENT)
        for changes, error in (
            ({"profile_blob": "0" * 64}, "execution_profile_pin"),
            ({"credential_ref": "OTHER_API_KEY"}, "execution_credential_binding"),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValidationError, error):
                require_reviewed_profile(experiment, replace(DEPLOYMENT, **changes))
        with self.assertRaisesRegex(ValidationError, "deployment_trust"):
            require_reviewed_profile(experiment, None)
        with self.assertRaisesRegex(ValidationError, "deployment_trust"):
            ExecutionTrust(Path("relative"), "a" * 64, "b" * 64, "SECRET")

    def test_rejects_modified_resolved_profile(self):
        p = EXPERIMENT.profile
        v = p.validators[0]
        mutations = (
            (
                {"policy": replace(p.policy, spacing_seconds=p.policy.spacing_seconds + 1)},
                "execution_profile_binding",
            ),
            ({"source_url": "https://example.invalid/changed"}, "execution_profile_binding"),
            (
                {
                    "validators": (
                        replace(
                            v,
                            provider=replace(
                                v.provider, endpoint="https://example.invalid/changed"
                            ),
                        ),
                        *p.validators[1:],
                    )
                },
                "execution_profile_binding",
            ),
            ({"manifest_bytes": p.manifest_bytes + b" "}, "execution_profile_pin"),
            ({"source_rights_bytes": p.source_rights_bytes + b" "}, "profile_rights_digest"),
            ({"selected_tasks_bytes": b"[]"}, "execution_profile_binding"),
        )
        for changes, error in mutations:
            with self.subTest(changes=changes), self.assertRaisesRegex(ValidationError, error):
                require_reviewed_profile(SimpleNamespace(profile=replace(p, **changes)), DEPLOYMENT)


class TestPlanFromApproval(unittest.TestCase):
    def _setup_current_profile(self):
        from pathlib import Path

        from features.auditor.tests.profile_fixture import ProfileFixture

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

        from features.auditor.auditor_utils import encode
        from features.auditor.tests.fixtures import IDENTITY, approval_record

        policy = self.profile.policy
        identity = replace(
            IDENTITY, actor="reviewer", workflow_id=1, workflow_path=".github/workflows/test.yml"
        )
        record = approval_record(self.profile, owner=identity.actor)
        kwargs = dict(identity=identity, now="2026-01-01T00:01:00+00:00")
        authorization = compose_authorization(self.experiment)
        plan = authorization.build_plan_from_approval(record, **kwargs)
        self.assertEqual(plan["attempts"], self.fixture.expected_attempts())
        self.assertEqual(plan["approval_ref"], "owner-approval-" + digest(encode(record)))
        self.assertEqual(plan["paid_budget"], 0)
        self.assertEqual(
            plan["provider_budgets"][policy.provider_id], {"requests": 3, "tokens": 9462}
        )
        unbound = dict(record, version=1)
        del unbound["profile_blob"]
        invalid = [
            unbound,
            dict(record, profile_blob="0" * 64),
            dict(record, paid_budget=1),
            dict(record, reserved_tokens=policy.reserved_tokens + 1),
            dict(record, daily_requests_available=policy.max_requests - 1),
            dict(record, owner="other"),
            dict(record, rights_ref="offline-fixture"),
        ]
        for candidate in invalid:
            with self.subTest(candidate=candidate), self.assertRaises(ValidationError):
                authorization.build_plan_from_approval(candidate, **kwargs)
        other = replace(self.experiment, profile=replace(self.profile, profile_blob="f" * 64))
        with self.assertRaisesRegex(ValidationError, "owner_approval_profile"):
            compose_authorization(other).build_plan_from_approval(record, **kwargs)
        with self.assertRaisesRegex(ValidationError, "owner_approval_window"):
            authorization.build_plan_from_approval(record, **dict(kwargs, now=record["expires_at"]))

    def test_rejects_missing_rights_and_budget(self):
        self._setup_academic_live()
        for k, v in (
            ("rights_ref", "not-authorized"),
            ("paid_budget", 1),
            ("daily_tokens_available", self.fixture.approval["reserved_tokens"] - 1),
            ("daily_requests_available", self.fixture.approval["requests"] - 1),
            ("exclusive_account_window", False),
            ("publish_normalized_results", False),
            ("public_subset_only", False),
        ):
            with self.subTest(k=k), self.assertRaises(ValidationError):
                compose_authorization(EXPERIMENT).build_plan_from_approval(
                    dict(self.fixture.approval, **{k: v}), now=self.fixture.now, identity=IDENTITY
                )
        with self.assertRaises(ValidationError):
            compose_authorization(EXPERIMENT).build_plan_from_approval(
                self.fixture.approval, now="2026-01-01T01:00:00+00:00", identity=IDENTITY
            )
        self.assertEqual(
            self.fixture.plan["approval_ref"],
            "owner-approval-" + digest(encode(self.fixture.approval)),
        )

    def test_requires_current_schema_and_exact_profile(self):
        self._setup_academic_live()
        current = self.fixture.approval
        self.assertEqual((current["schema"], current["version"]), ("owner-approval", 2))
        self.assertEqual(current["profile_blob"], PROFILE_BLOB)
        self.assertEqual(
            compose_authorization(EXPERIMENT).build_plan_from_approval(
                current, now=self.fixture.now, identity=IDENTITY
            ),
            self.fixture.plan,
        )
        for key in ("version", "profile_blob"):
            missing = dict(current)
            del missing[key]
            with self.assertRaisesRegex(ValidationError, "owner_approval"):
                compose_authorization(EXPERIMENT).build_plan_from_approval(
                    missing, now=self.fixture.now, identity=IDENTITY
                )
        invalid = [dict(current, schema="unknown"), dict(current, extra=True)]
        invalid += [dict(current, version=v) for v in (0, 1, 3, True, "2", None)]
        for record in invalid:
            with (
                self.subTest(record=record),
                self.assertRaisesRegex(ValidationError, "owner_approval"),
            ):
                compose_authorization(EXPERIMENT).build_plan_from_approval(
                    record, now=self.fixture.now, identity=IDENTITY
                )
        with self.assertRaisesRegex(ValidationError, "owner_approval_profile"):
            compose_authorization(EXPERIMENT).build_plan_from_approval(
                dict(current, profile_blob="0" * 64), now=self.fixture.now, identity=IDENTITY
            )


class TestValidateReservationBinding(unittest.TestCase):
    def setUp(self):
        self.fixture = f = ExecutionFixture()
        self.event = dict(
            repository=IDENTITY.repository,
            ref=IDENTITY.ref,
            actor=IDENTITY.actor,
            event_name="push",
            run_attempt=1,
            before=f.binding["reservation_commit"],
            after=f.binding["activation_sha"],
            run_id=f.binding["run_id"],
            message=build_activation_message(f.plan, f.binding["reservation_commit"]),
        )
        self.args = dict(
            plan=f.plan,
            journal_snapshot=(f.binding["reservation_commit"], f.reserved),
            reservation_commit=f.binding["reservation_commit"],
            activation_sha=f.binding["activation_sha"],
            event=self.event,
            identity=IDENTITY,
            now=f.now,
        )

    def test_binds_exact_reserved_parent_and_run(self):
        self.assertEqual(
            compose_authorization(EXPERIMENT).validate_reservation_binding(**self.args),
            self.fixture.binding,
        )

    def test_rejects_event_mismatch(self):
        for key, value in (
            ("actor", "other"),
            ("ref", "refs/heads/dev"),
            ("event_name", "pull_request"),
            ("run_attempt", 2),
            ("before", self.fixture.plan["revision"]),
            ("after", "d" * 64),
            ("message", "different"),
            ("run_id", "0"),
            ("repository", "other/repo"),
        ):
            with self.subTest(field=key), self.assertRaises(ValidationError):
                compose_authorization(EXPERIMENT).validate_reservation_binding(
                    **dict(self.args, event=dict(self.event, **{key: value}))
                )

    def test_rejects_unreserved_tampered_expired_or_consumed_plan(self):
        f = self.fixture
        bad = deepcopy(f.reserved)
        bad["batches"][0]["attempts"][0]["reserved_tokens"] += 1
        for changes in (
            dict(journal_snapshot=("d" * 64, f.reserved)),
            dict(journal_snapshot=(f.binding["reservation_commit"], create_initial_state())),
            dict(plan=dict(f.plan, approval_ref="other")),
            dict(journal_snapshot=(f.binding["reservation_commit"], bad)),
            dict(journal_snapshot=(f.binding["reservation_commit"], f.claimed)),
            dict(now=f.plan["expires_at"]),
        ):
            with self.subTest(changes=list(changes)), self.assertRaises(ValidationError):
                compose_authorization(EXPERIMENT).validate_reservation_binding(
                    **dict(self.args, **changes)
                )


class TestVerifyClaimReadback(unittest.TestCase):
    def setUp(self):
        self.fixture = ExecutionFixture()

    def test_does_not_grant_execution_authority(self):
        result = self.fixture.check_claim_readback()
        self.assertIs(result["execution_authorized"], False)
        self.assertEqual(result["claim_commit"], self.fixture.head)
        self.assertEqual(result["state_sha256"], digest(encode(self.fixture.claimed)))

    def test_rejects_mismatched_run_or_activation(self):
        for key, value in (
            ("run_id", "124"),
            ("activation_sha", "f" * 64),
            ("plan_sha256", "f" * 64),
            ("reservation_commit", "f" * 64),
        ):
            with self.subTest(field=key), self.assertRaises(ValidationError):
                self.fixture.check_claim_readback(
                    binding=dict(self.fixture.binding, **{key: value})
                )

    def test_rejects_wrong_nonce_and_head(self):
        with self.assertRaises(ValidationError):
            self.fixture.check_claim_readback(nonce="f" * 64)
        with self.assertRaises(ValidationError):
            self.fixture.check_claim_readback(
                after=(self.fixture.binding["reservation_commit"], self.fixture.claimed)
            )

    def test_rejects_changed_transition(self):
        altered = deepcopy(self.fixture.claimed)
        altered["batches"][0]["rights_ref"] = "forged-rights"
        with self.assertRaises(ValidationError):
            self.fixture.check_claim_readback(after=(self.fixture.head, altered))
        with self.assertRaises(ValidationError):
            self.fixture.check_claim_readback(after=(self.fixture.head, self.fixture.reserved))

    def test_rejects_expired_or_future_claim(self):
        for now in ("2026-01-01T01:00:00+00:00", "2026-01-01T00:01:59+00:00"):
            with self.subTest(now=now), self.assertRaises(ValidationError):
                self.fixture.check_claim_readback(now=now)
