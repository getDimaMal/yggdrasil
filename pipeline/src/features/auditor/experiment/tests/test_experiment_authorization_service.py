import tempfile
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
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


def test_requires_external_profile_and_credential_review(subtests):
    experiment = EXPERIMENT
    require_reviewed_profile(experiment, DEPLOYMENT)
    for changes, error in (
        ({"profile_blob": "0" * 64}, "execution_profile_pin"),
        ({"credential_ref": "OTHER_API_KEY"}, "execution_credential_binding"),
    ):
        with subtests.test(changes=changes), pytest.raises(ValidationError, match=error):
            require_reviewed_profile(experiment, replace(DEPLOYMENT, **changes))
    with pytest.raises(ValidationError, match="deployment_trust"):
        require_reviewed_profile(experiment, None)
    with pytest.raises(ValidationError, match="deployment_trust"):
        ExecutionTrust(Path("relative"), "a" * 64, "b" * 64, "SECRET")


def test_rejects_modified_resolved_profile(subtests):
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
                        provider=replace(v.provider, endpoint="https://example.invalid/changed"),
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
        with subtests.test(changes=changes), pytest.raises(ValidationError, match=error):
            require_reviewed_profile(SimpleNamespace(profile=replace(p, **changes)), DEPLOYMENT)


@pytest.fixture
def profile_fixture():
    from features.auditor.tests.profile_fixture import ProfileFixture

    with tempfile.TemporaryDirectory() as directory:
        yield ProfileFixture(Path(directory))


@pytest.fixture
def execution():
    return ExecutionFixture()


def test_binds_exact_profile_and_budget(profile_fixture, subtests):
    from dataclasses import replace

    from features.auditor.auditor_utils import encode
    from features.auditor.tests.fixtures import IDENTITY, approval_record

    profile = profile_fixture.experiment.profile
    experiment = profile_fixture.experiment
    policy = profile.policy
    identity = replace(
        IDENTITY, actor="reviewer", workflow_id=1, workflow_path=".github/workflows/test.yml"
    )
    record = approval_record(profile, owner=identity.actor)
    kwargs = dict(identity=identity, now="2026-01-01T00:01:00+00:00")
    authorization = compose_authorization(experiment)
    plan = authorization.build_plan_from_approval(record, **kwargs)
    assert plan["attempts"] == profile_fixture.expected_attempts()
    assert plan["approval_ref"] == "owner-approval-" + digest(encode(record))
    assert plan["paid_budget"] == 0
    assert plan["provider_budgets"][policy.provider_id] == {"requests": 3, "tokens": 9462}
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
        with subtests.test(candidate=candidate), pytest.raises(ValidationError):
            authorization.build_plan_from_approval(candidate, **kwargs)
    other = replace(experiment, profile=replace(profile, profile_blob="f" * 64))
    with pytest.raises(ValidationError, match="owner_approval_profile"):
        compose_authorization(other).build_plan_from_approval(record, **kwargs)
    with pytest.raises(ValidationError, match="owner_approval_window"):
        authorization.build_plan_from_approval(record, **dict(kwargs, now=record["expires_at"]))


def test_rejects_missing_rights_and_budget(execution, subtests):
    for k, v in (
        ("rights_ref", "not-authorized"),
        ("paid_budget", 1),
        ("daily_tokens_available", execution.approval["reserved_tokens"] - 1),
        ("daily_requests_available", execution.approval["requests"] - 1),
        ("exclusive_account_window", False),
        ("publish_normalized_results", False),
        ("public_subset_only", False),
    ):
        with subtests.test(k=k), pytest.raises(ValidationError):
            compose_authorization(EXPERIMENT).build_plan_from_approval(
                dict(execution.approval, **{k: v}), now=execution.now, identity=IDENTITY
            )
    with pytest.raises(ValidationError):
        compose_authorization(EXPERIMENT).build_plan_from_approval(
            execution.approval, now="2026-01-01T01:00:00+00:00", identity=IDENTITY
        )
    assert execution.plan["approval_ref"] == "owner-approval-" + digest(encode(execution.approval))


def test_requires_current_schema_and_exact_profile(execution, subtests):
    current = execution.approval
    assert (current["schema"], current["version"]) == ("owner-approval", 2)
    assert current["profile_blob"] == PROFILE_BLOB
    plan = compose_authorization(EXPERIMENT).build_plan_from_approval(
        current, now=execution.now, identity=IDENTITY
    )
    assert plan == execution.plan
    for key in ("version", "profile_blob"):
        missing = dict(current)
        del missing[key]
        with pytest.raises(ValidationError, match="owner_approval"):
            compose_authorization(EXPERIMENT).build_plan_from_approval(
                missing, now=execution.now, identity=IDENTITY
            )
    invalid = [dict(current, schema="unknown"), dict(current, extra=True)]
    invalid += [dict(current, version=v) for v in (0, 1, 3, True, "2", None)]
    for record in invalid:
        with subtests.test(record=record), pytest.raises(ValidationError, match="owner_approval"):
            compose_authorization(EXPERIMENT).build_plan_from_approval(
                record, now=execution.now, identity=IDENTITY
            )
    with pytest.raises(ValidationError, match="owner_approval_profile"):
        compose_authorization(EXPERIMENT).build_plan_from_approval(
            dict(current, profile_blob="0" * 64), now=execution.now, identity=IDENTITY
        )


@pytest.fixture
def reservation(execution):
    f = execution
    event = dict(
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
    args = dict(
        plan=f.plan,
        journal_snapshot=(f.binding["reservation_commit"], f.reserved),
        reservation_commit=f.binding["reservation_commit"],
        activation_sha=f.binding["activation_sha"],
        event=event,
        identity=IDENTITY,
        now=f.now,
    )
    return f, event, args


def test_binds_exact_reserved_parent_and_run(reservation):
    f, _, args = reservation
    assert compose_authorization(EXPERIMENT).validate_reservation_binding(**args) == f.binding


def test_rejects_event_mismatch(reservation, subtests):
    f, event, args = reservation
    for key, value in (
        ("actor", "other"),
        ("ref", "refs/heads/dev"),
        ("event_name", "pull_request"),
        ("run_attempt", 2),
        ("before", f.plan["revision"]),
        ("after", "d" * 64),
        ("message", "different"),
        ("run_id", "0"),
        ("repository", "other/repo"),
    ):
        with subtests.test(field=key), pytest.raises(ValidationError):
            compose_authorization(EXPERIMENT).validate_reservation_binding(
                **dict(args, event=dict(event, **{key: value}))
            )


def test_rejects_unreserved_tampered_expired_or_consumed_plan(reservation, subtests):
    f, _, args = reservation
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
        with subtests.test(changes=list(changes)), pytest.raises(ValidationError):
            compose_authorization(EXPERIMENT).validate_reservation_binding(**dict(args, **changes))


def test_does_not_grant_execution_authority(execution):
    result = execution.check_claim_readback()
    assert result["execution_authorized"] is False
    assert result["claim_commit"] == execution.head
    assert result["state_sha256"] == digest(encode(execution.claimed))


def test_rejects_mismatched_run_or_activation(execution, subtests):
    for key, value in (
        ("run_id", "124"),
        ("activation_sha", "f" * 64),
        ("plan_sha256", "f" * 64),
        ("reservation_commit", "f" * 64),
    ):
        with subtests.test(field=key), pytest.raises(ValidationError):
            execution.check_claim_readback(binding=dict(execution.binding, **{key: value}))


def test_rejects_wrong_nonce_and_head(execution):
    with pytest.raises(ValidationError):
        execution.check_claim_readback(nonce="f" * 64)
    with pytest.raises(ValidationError):
        execution.check_claim_readback(
            after=(execution.binding["reservation_commit"], execution.claimed)
        )


def test_rejects_changed_transition(execution):
    altered = deepcopy(execution.claimed)
    altered["batches"][0]["rights_ref"] = "forged-rights"
    with pytest.raises(ValidationError):
        execution.check_claim_readback(after=(execution.head, altered))
    with pytest.raises(ValidationError):
        execution.check_claim_readback(after=(execution.head, execution.reserved))


@pytest.mark.parametrize("now", ["2026-01-01T01:00:00+00:00", "2026-01-01T00:01:59+00:00"])
def test_rejects_expired_or_future_claim(execution, now):
    with pytest.raises(ValidationError):
        execution.check_claim_readback(now=now)
