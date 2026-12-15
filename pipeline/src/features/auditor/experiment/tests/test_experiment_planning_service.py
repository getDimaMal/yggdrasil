import copy
from datetime import datetime, timedelta, timezone

import pytest
from features.auditor.auditor_utils import ValidationError
from features.auditor.journal import create_initial_state
from features.auditor.tests.fixtures import EXPERIMENT, MOCK_EXPERIMENT
from pipeline_composition import compose_planning


@pytest.fixture
def reservation():
    prepared = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]
    now = datetime.now(timezone.utc)

    def plan():
        caps = {}
        for p in prepared:
            counter = caps.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            counter["requests"] += 1
            counter["tokens"] += 10000
        return compose_planning(EXPERIMENT).build_plan(
            activation_id="a",
            approval_ref="fixture",
            revision="a" * 64,
            expires_at=(now + timedelta(hours=1)).isoformat(),
            prepared=prepared,
            reservations={p.identity["request_sha256"]: 10000 for p in prepared},
            provider_budgets=caps,
            rights_ref="fixture",
        )

    return prepared, now, plan


def test_rejects_tampered_plan_and_expiry(reservation):
    prepared, now, build_plan = reservation
    plan = build_plan()
    plan["provider_budgets"]["fixture-provider"]["requests"] = 2
    with pytest.raises(ValidationError, match="provider_budget"):
        compose_planning(MOCK_EXPERIMENT).reserve_batch(
            create_initial_state(), plan, prepared, now=now.isoformat()
        )
    with pytest.raises(ValidationError, match="approval_expired"):
        compose_planning(MOCK_EXPERIMENT).reserve_batch(
            create_initial_state(),
            build_plan(),
            prepared,
            now=(now + timedelta(hours=2)).isoformat(),
        )


def test_rejects_missing_or_synthetic_requests():
    p = EXPERIMENT.prepare_synthetic("validator-b")
    kwargs = dict(
        activation_id="offline-fixture",
        approval_ref="fixture",
        rights_ref="fixture",
        revision="a" * 64,
        expires_at="2099-01-01T00:00:00+00:00",
    )
    with pytest.raises(ValidationError, match="academic_request_set"):
        compose_planning(EXPERIMENT).build_experiment_plan([p], **kwargs)
    with pytest.raises(ValidationError, match="academic_request_binding"):
        compose_planning(EXPERIMENT).build_experiment_plan([p] * 12, **kwargs)


@pytest.fixture
def plan_args():
    prepared = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]
    args = dict(
        activation_id="fixture-1",
        approval_ref="fixture-only",
        revision="a" * 64,
        expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        prepared=prepared,
        reservations={p.identity["request_sha256"]: 10000 for p in prepared},
        provider_budgets={"fixture-provider": {"requests": 3, "tokens": 30000}},
        rights_ref="synthetic-only",
    )
    compose_planning(EXPERIMENT).build_plan(**args)
    return args


def test_enforces_shared_provider_and_zero_paid_budget(plan_args):
    bad = copy.deepcopy(plan_args["provider_budgets"])
    bad["fixture-provider"]["requests"] = 2
    with pytest.raises(ValidationError, match="provider_budget"):
        compose_planning(EXPERIMENT).build_plan(**dict(plan_args, provider_budgets=bad))
    with pytest.raises(ValidationError, match="paid_budget"):
        compose_planning(EXPERIMENT).build_plan(**plan_args, paid_budget=1)
    with pytest.raises(ValidationError, match="token_reservation"):
        args = dict(plan_args, reservations={k: 1 for k in plan_args["reservations"]})
        compose_planning(EXPERIMENT).build_plan(**args)


def test_aggregates_shared_provider_budget():
    p, q = [EXPERIMENT.prepare_synthetic(n) for n in ("validator-b", "validator-c")]
    plan = compose_planning(EXPERIMENT).build_plan(
        activation_id="cohort-fixture",
        approval_ref="fixture",
        rights_ref="fixture",
        revision="a" * 64,
        expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        prepared=[p, q],
        reservations={v.identity["request_sha256"]: 6000 for v in (p, q)},
        provider_budgets={"fixture-provider": {"requests": 2, "tokens": 12000}},
    )
    assert plan["provider_budgets"]["fixture-provider"] == {"requests": 2, "tokens": 12000}
    with pytest.raises(ValidationError, match="provider_budget"):
        compose_planning(EXPERIMENT).build_plan(
            activation_id="cohort-fixture",
            approval_ref="fixture",
            rights_ref="fixture",
            revision="a" * 64,
            expires_at=plan["expires_at"],
            prepared=[p, q],
            reservations={v.identity["request_sha256"]: 6000 for v in (p, q)},
            provider_budgets={"fixture-provider": {"requests": 2, "tokens": 8000}},
        )
