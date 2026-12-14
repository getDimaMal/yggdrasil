"""Plan assembly and durable reservation validation for an explicitly selected experiment."""

from auditor import journal_state as journal
from auditor.auditor_utils import HEX, ID, encode, positive, require, utc
from auditor.models.experiment import MAX_BATCH_REQUESTS
from auditor.models.wire import REQUEST_LIMIT


# Bind journal identities to the explicitly selected experiment contract.
def validate_identity(identity, *, experiment):
    journal.validate_identity_shape(identity)
    experiment.validate_identity(identity)


def index_state(state, *, experiment):
    return journal.index_state(state, identity_check=experiment.validate_identity)


def append_validated_plan(previous, plan, *, experiment, now=None):
    return journal.append_validated_plan(
        previous, plan, identity_check=experiment.validate_identity, now=now
    )


def claim_batch(previous, *, binding, nonce, experiment, now=None, observation=None):
    return journal.claim_batch(
        previous,
        binding=binding,
        nonce=nonce,
        identity_check=experiment.validate_identity,
        now=now,
        observation=observation,
    )


def verify_transition(previous, candidate, *, experiment, previous_commit=None):
    return journal.verify_transition(
        previous,
        candidate,
        identity_check=experiment.validate_identity,
        previous_commit=previous_commit,
    )


def build_plan(
    *,
    activation_id,
    approval_ref,
    revision,
    expires_at,
    prepared,
    reservations,
    provider_budgets,
    rights_ref,
    experiment,
    paid_budget=0,
):
    """
    Build a manifest to be reviewed by the owner before any execution.

    reservations maps request hashes to conservative reviewed token bounds.
    provider_budgets are remaining ALLOCATED batch budgets, not provider quotas.
    """
    require(
        all(
            isinstance(v, str) and ID.fullmatch(v)
            for v in (activation_id, approval_ref, rights_ref)
        ),
        "approval_metadata",
    )
    require(isinstance(revision, str) and HEX.fullmatch(revision), "revision")
    require(type(paid_budget) is int and paid_budget == 0, "paid_budget")
    expiry = utc(expires_at).isoformat()
    require(0 < len(prepared) <= MAX_BATCH_REQUESTS, "batch_size")
    attempts = []
    seen = set()
    totals = {}
    scope = prepared[0].scope
    for p in prepared:
        require(
            p.scope == scope and scope in ("synthetic", experiment.profile.scope), "mixed_scope"
        )
        require(
            p.validator == experiment.validators().get(p.validator.id), "validator_configuration"
        )
        require(
            0 < len(p.body) <= min(REQUEST_LIMIT, experiment.profile.policy.max_request_bytes),
            "request_size",
        )
        identity = p.identity
        key = (p.task_id, p.validator.id)
        require(key not in seen, "duplicate_task_validator")
        seen.add(key)
        request_hash = identity["request_sha256"]
        token_bound = reservations.get(request_hash)
        # Caller must review input token estimate incl. provider framing.
        # Byte count + output cap is a deliberately conservative local floor,
        # not a guarantee of provider tokenizer accounting.
        require(
            positive(token_bound) and token_bound >= len(p.body) + p.validator.max_output_tokens,
            "token_reservation",
        )
        attempts.append({"identity": identity, "reserved_tokens": token_bound})
        counter = totals.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
        counter["requests"] += 1
        counter["tokens"] += token_bound
    require(
        set(reservations) == {a["identity"]["request_sha256"] for a in attempts}, "reservation_set"
    )
    require(set(provider_budgets) == set(totals), "provider_budget_set")
    for name, total in totals.items():
        cap = provider_budgets[name]
        require(
            isinstance(cap, dict)
            and set(cap) == {"requests", "tokens"}
            and all(positive(n) for n in cap.values()),
            "invalid_budget",
        )
        require(all(total[k] <= cap[k] for k in total), "provider_budget")
    if scope == "synthetic":
        require(
            len({a["identity"]["validator_id"] for a in attempts}) == len(attempts),
            "synthetic_repeat",
        )
    return {
        "schema": journal.BATCH_PLAN_SCHEMA,
        "version": journal.BATCH_PLAN_VERSION,
        "activation_id": activation_id,
        "approval_ref": approval_ref,
        "rights_ref": rights_ref,
        "revision": revision,
        "expires_at": expiry,
        "paid_budget": 0,
        "scope": scope,
        "provider_budgets": provider_budgets,
        "attempts": sorted(attempts, key=lambda a: a["identity"]["request_sha256"]),
    }


def experiment_plan(
    prepared, *, activation_id, approval_ref, revision, expires_at, rights_ref, experiment
):
    prepared = tuple(prepared)
    reservations = experiment.reservations(prepared)
    policy = experiment.profile.policy
    return build_plan(
        activation_id=activation_id,
        approval_ref=approval_ref,
        revision=revision,
        expires_at=expires_at,
        prepared=prepared,
        reservations=reservations,
        provider_budgets={
            policy.provider_id: {"requests": policy.max_requests, "tokens": policy.reserved_tokens}
        },
        rights_ref=rights_ref,
        paid_budget=policy.paid_budget,
        experiment=experiment,
    )


def reserve_batch(previous, approved_plan, prepared, *, experiment, now=None):
    """
    Construct an append-only replacement; caller MUST atomically publish it.

    All attempts are held before launch, even if the job crashes or never
    starts. No implicit refund, reset, expiry-based release or retry.
    """
    plan = approved_plan
    # Rebuild rather than trusting externally supplied costs or identities.
    expected = build_plan(
        activation_id=plan["activation_id"],
        approval_ref=plan["approval_ref"],
        revision=plan["revision"],
        expires_at=plan["expires_at"],
        prepared=prepared,
        reservations={
            a["identity"]["request_sha256"]: a["reserved_tokens"] for a in plan["attempts"]
        },
        provider_budgets=plan["provider_budgets"],
        rights_ref=plan["rights_ref"],
        paid_budget=plan["paid_budget"],
        experiment=experiment,
    )
    require(encode(expected) == encode(plan), "plan_binding")
    return append_validated_plan(previous, plan, now=now, experiment=experiment)


def reconstruct(*, experiment, source_stream, verify_node):
    """Explicit source acquisition; the application receives a bounded reader."""
    return experiment.reconstruct(source_stream, verify_node)
