"""Plan assembly for the frozen v1 pilot. No new execution scope."""
from functools import partial
from auditor.contracts import REQUEST_LIMIT
from auditor.integrity import HEX, ID, require, utc, positive, encode, digest
from auditor.protocols.wa_va_multi_agent_v1 import (historical_validators, frozen_reservations,
    RESERVED_TOKENS, MINUTE_TOKENS, DAILY_TOKENS, validate_identity as validate_protocol_identity)
from auditor.protocols import wa_va_multi_agent_v1 as protocol
from auditor.storage import journal

# The v1 journal uses the frozen validator contract, not the active catalog.
def validate_identity(identity):
    journal.validate_identity_shape(identity)
    validate_protocol_identity(identity)

index = partial(journal.index, identity_check=validate_protocol_identity)
append_validated_plan = partial(journal.append_validated_plan, identity_check=validate_protocol_identity)
claim_batch = partial(journal.claim_batch, identity_check=validate_protocol_identity)
verify_extension = partial(journal.verify_extension, identity_check=validate_protocol_identity)

def make_plan(*, activation_id, approval_ref, revision, expires_at, prepared,
              reservations, provider_budgets, rights_ref, paid_budget=0):
    """Build a manifest to be reviewed by the owner before any execution.

    reservations maps request hashes to conservative reviewed token bounds.
    provider_budgets are remaining ALLOCATED batch budgets, not provider quotas.
    """
    require(all(isinstance(v, str) and ID.fullmatch(v)
                for v in (activation_id, approval_ref, rights_ref)), "approval_metadata")
    require(isinstance(revision, str) and HEX.fullmatch(revision), "revision")
    require(type(paid_budget) is int and paid_budget == 0, "paid_budget")
    expiry = utc(expires_at).isoformat()
    require(0 < len(prepared) <= 12, "batch_size")
    attempts = []
    seen = set()
    totals = {}
    scope = prepared[0].scope
    for p in prepared:
        require(p.scope == scope and scope in ("synthetic", "frozen_wa_va"), "mixed_scope")
        require(p.validator == historical_validators().get(p.validator.id), "validator_configuration")
        require(len(p.body) <= REQUEST_LIMIT, "request_size")
        identity = p.identity
        key = (p.task_id, p.validator.id)
        require(key not in seen, "duplicate_task_validator")
        seen.add(key)
        request_hash = identity["request_sha256"]
        token_bound = reservations.get(request_hash)
        # Caller must review input token estimate incl. provider framing.
        # Byte count + output cap is a deliberately conservative local floor,
        # not a guarantee of provider tokenizer accounting.
        require(positive(token_bound) and token_bound >= len(p.body) + p.validator.max_output,
                "token_reservation")
        attempts.append({"identity": identity, "reserved_tokens": token_bound})
        counter = totals.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
        counter["requests"] += 1
        counter["tokens"] += token_bound
    require(set(reservations) == {a["identity"]["request_sha256"] for a in attempts},
            "reservation_set")
    require(set(provider_budgets) == set(totals), "provider_budget_set")
    for name, total in totals.items():
        cap = provider_budgets[name]
        require(isinstance(cap, dict) and set(cap) == {"requests", "tokens"}
                and all(positive(n) for n in cap.values()), "invalid_budget")
        require(all(total[k] <= cap[k] for k in total), "provider_budget")
    if scope == "synthetic":
        require(len({a["identity"]["validator_id"] for a in attempts}) == len(attempts),
                "synthetic_repeat")
    return {"schema": "yggdrasil-batch-reservation-v1", "activation_id": activation_id,
            "approval_ref": approval_ref, "rights_ref": rights_ref, "revision": revision,
            "expires_at": expiry, "paid_budget": 0, "scope": scope,
            "provider_budgets": provider_budgets,
            "attempts": sorted(attempts, key=lambda a: a["identity"]["request_sha256"])}

def candidate_plan(prepared, *, activation_id, approval_ref, revision, expires_at, rights_ref):
    prepared = tuple(prepared)
    reservations = frozen_reservations(prepared)
    return make_plan(activation_id=activation_id, approval_ref=approval_ref,
        revision=revision, expires_at=expires_at, prepared=prepared,
        reservations=reservations, provider_budgets={"groq":{"requests":8,"tokens":RESERVED_TOKENS}},
        rights_ref=rights_ref, paid_budget=0)


def reserve_batch(previous, approved_plan, prepared, *, now=None):
    """Construct an append-only replacement; caller MUST atomically publish it.

    All attempts are held before launch, even if the job crashes or never
    starts. No implicit refund, reset, expiry-based release or retry.
    """
    plan = approved_plan
    # Rebuild rather than trusting externally supplied costs or identities.
    expected = make_plan(activation_id=plan["activation_id"],
        approval_ref=plan["approval_ref"], revision=plan["revision"],
        expires_at=plan["expires_at"], prepared=prepared,
        reservations={a["identity"]["request_sha256"]: a["reserved_tokens"]
                      for a in plan["attempts"]},
        provider_budgets=plan["provider_budgets"], rights_ref=plan["rights_ref"],
        paid_budget=plan["paid_budget"])
    require(encode(expected) == encode(plan), "plan_binding")
    return append_validated_plan(previous,plan,now=now)

def reconstruct(*,groq_pilot=False):
    """Explicit source acquisition; the protocol receives a bounded reader."""
    from sources import stream
    from common import URL
    return protocol.reconstruct(lambda consume, sha: stream(URL,consume,512*1024*1024,sha),
                                groq_pilot=groq_pilot)
