"""Offline append-only batch reservation state for a trusted Git controller.

The controller must read the current protected remote ref and publish the
next snapshot via an atomic compare-and-swap before authorizing one run.
No network, GitHub secrets, live execution or automatic retries here.
"""
from datetime import datetime, timezone
import json

from review_adapters import PROVIDERS, PROTOCOL, ValidationError, digest, encode
from review_ledger import make_plan, require, utc, HEX, ID, positive

SCHEMA = "yggdrasil-cross-run-reservations-v1"
IDENTITY = {"protocol", "baseline_protocol_sha256", "scope", "task_id",
            "source_sha256", "tasks_sha256", "payload_sha256", "validator_id",
            "provider", "model", "request_sha256"}

def initial():
    """Only for explicit first-time initialization, never missing-state recovery."""
    return {"schema": SCHEMA, "batches": []}

def semantic_key(i):
    # Exclude activation ID, revision and transport/request parameters so
    # changing those cannot silently repeat an already reserved comparison.
    return digest(encode({k: i[k] for k in (
        "protocol", "baseline_protocol_sha256", "scope", "task_id",
        "source_sha256", "tasks_sha256", "payload_sha256", "validator_id", "model")}))

def validate_identity(i):
    require(isinstance(i, dict) and set(i) == IDENTITY, "journal_identity")
    require(i["protocol"] == PROTOCOL and i["scope"] in ("synthetic", "frozen_wa_va"),
            "journal_scope")
    require(isinstance(i["task_id"], str) and ID.fullmatch(i["task_id"]), "journal_task")
    p = PROVIDERS.get(i["validator_id"])
    require(p is not None and (i["provider"], i["model"]) == (p.name, p.model),
            "journal_model")
    for k in ("baseline_protocol_sha256", "payload_sha256", "request_sha256"):
        require(isinstance(i[k], str) and HEX.fullmatch(i[k]), "journal_digest")
    for k in ("source_sha256", "tasks_sha256"):
        require(isinstance(i[k], str) and (bool(HEX.fullmatch(i[k]))
                if i["scope"] == "frozen_wa_va" else i[k] == ""), "journal_digest")

def index(state):
    """Validate metadata-only snapshots; reject duplicate and malformed history."""
    require(isinstance(state, dict) and set(state) == {"schema", "batches"}
            and state["schema"] == SCHEMA and isinstance(state["batches"], list),
            "journal_schema")
    activations, requests, semantic = set(), set(), set()
    for batch in state["batches"]:
        require(isinstance(batch, dict) and set(batch) == {"plan_hash", "activation_id",
            "revision", "reserved_at", "expires_at", "attempts"}, "journal_batch")
        for k in ("plan_hash", "revision"):
            require(isinstance(batch[k], str) and HEX.fullmatch(batch[k]), "journal_digest")
        aid = batch["activation_id"]
        require(isinstance(aid, str) and ID.fullmatch(aid) and aid not in activations,
                "activation_reused")
        activations.add(aid)
        require(utc(batch["reserved_at"]) < utc(batch["expires_at"]), "journal_expiry")
        require(isinstance(batch["attempts"], list) and 0 < len(batch["attempts"]) <= 12,
                "journal_attempts")
        for attempt in batch["attempts"]:
            require(isinstance(attempt, dict) and set(attempt) == {"identity", "reserved_tokens"}
                    and positive(attempt["reserved_tokens"]), "journal_attempt")
            i = attempt["identity"]
            validate_identity(i)
            key = semantic_key(i)
            require(i["request_sha256"] not in requests and key not in semantic,
                    "cross_activation_duplicate")
            requests.add(i["request_sha256"])
            semantic.add(key)
    return activations, requests, semantic

def reserve_batch(previous, approved_plan, prepared, *, now=None):
    """Construct an append-only replacement; caller MUST atomically publish it.

    All attempts are held before launch, even if the job crashes or never
    starts. No implicit refund, reset, expiry-based release or retry.
    """
    activations, requests, semantic = index(previous)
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
    now = datetime.now(timezone.utc) if now is None else utc(now)
    require(now < utc(plan["expires_at"]), "approval_expired")
    require(plan["activation_id"] not in activations, "activation_reused")
    for a in plan["attempts"]:
        i = a["identity"]
        validate_identity(i)
        require(i["request_sha256"] not in requests and semantic_key(i) not in semantic,
                "cross_activation_duplicate")
    record = {"plan_hash": digest(encode(plan)), "activation_id": plan["activation_id"],
              "revision": plan["revision"], "reserved_at": now.isoformat(),
              "expires_at": plan["expires_at"], "attempts": plan["attempts"]}
    # Return detached, canonical JSON; no raw prompts, source text or credentials.
    result = json.loads(encode({"schema": SCHEMA, "batches": previous["batches"] + [record]}))
    index(result)
    return result

def verify_extension(previous, candidate):
    index(previous)
    index(candidate)
    require(len(candidate["batches"]) == len(previous["batches"]) + 1
            and encode(candidate["batches"][:-1]) == encode(previous["batches"]),
            "journal_not_append_only")
    return digest(encode(candidate))
