"""Offline append-only batch reservation state for a trusted Git controller.

The controller must read the current protected remote ref and publish the
next snapshot via an atomic compare-and-swap before authorizing one run.
No network, GitHub secrets, live execution or automatic retries here.
"""
from datetime import datetime, timezone
import json

from auditor.adapters import HISTORICAL_VALIDATORS, PROTOCOL, ValidationError, digest, encode
from auditor.ledger import make_plan, require, utc, HEX, ID, positive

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
    p = HISTORICAL_VALIDATORS.get(i["validator_id"])
    require(p is not None and (i["provider"], i["model"]) == (p.provider.id, p.model.name),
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
    run_ids, nonces = set(), set()
    for batch in state["batches"]:
        require(isinstance(batch, dict) and set(batch) in ({"plan_hash", "activation_id",
            "revision", "reserved_at", "expires_at", "attempts"},
            {"plan_hash", "activation_id", "revision", "reserved_at", "expires_at", "attempts", "claim"},
            {"plan_hash", "activation_id", "revision", "reserved_at", "expires_at", "attempts", "claim", "result"}), "journal_batch")
        for k in ("plan_hash", "revision"):
            require(isinstance(batch[k], str) and HEX.fullmatch(batch[k]), "journal_digest")
        aid = batch["activation_id"]
        require(isinstance(aid, str) and ID.fullmatch(aid) and aid not in activations,
                "activation_reused")
        activations.add(aid)
        require(utc(batch["reserved_at"]) < utc(batch["expires_at"]), "journal_expiry")
        if "claim" in batch:
            c = batch["claim"]
            require(isinstance(c, dict) and set(c) == {"reservation_commit", "activation_sha",
                    "run_id", "nonce", "claimed_at"}, "claim_schema")
            for k in ("reservation_commit", "activation_sha", "nonce"):
                require(isinstance(c[k], str) and HEX.fullmatch(c[k]), "claim_digest")
            run = c["run_id"]
            require(isinstance(run, str) and run.isascii() and run.isdigit()
                    and 0 < len(run) <= 24 and run[0] != "0" and run not in run_ids,
                    "claim_run_id")
            require(c["nonce"] not in nonces and c["activation_sha"] != batch["revision"],
                    "claim_reused")
            require(utc(batch["reserved_at"]) <= utc(c["claimed_at"]) < utc(batch["expires_at"]),
                    "claim_expiry")
            run_ids.add(run)
            nonces.add(c["nonce"])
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
        if "result" in batch:
            r=batch["result"]
            require(isinstance(r,dict) and set(r)=={"claim_commit","bundle_sha256",
                "recorded_at","totals"} and "claim" in batch,"journal_result")
            require(all(isinstance(r[k],str) and HEX.fullmatch(r[k])
                for k in ("claim_commit","bundle_sha256")),"journal_result")
            require(utc(r["recorded_at"])>=utc(batch["claim"]["claimed_at"])
                and len({a["identity"]["scope"] for a in batch["attempts"]})==1,
                "journal_result")
            totals=r["totals"]
            require(isinstance(totals,dict) and set(totals)=={"attempts","attempted",
                "provisional","not_run","usage_unknown","reported_tokens","reserved_tokens","overruns"}
                and all(type(n) is int and n>=0 for n in totals.values())
                and totals["attempts"]==len(batch["attempts"])
                and totals["attempted"]+totals["not_run"]==totals["attempts"]
                and totals["provisional"]+totals["usage_unknown"]==totals["attempted"]
                and totals["reserved_tokens"]==sum(a["reserved_tokens"] for a in batch["attempts"])
                and totals["overruns"]<=totals["provisional"],"journal_result_totals")
    return activations, requests, semantic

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

def append_validated_plan(previous,plan,*,now=None):
    """Metadata transition only; caller must independently validate exact plan."""
    activations, requests, semantic = index(previous)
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

def claim_batch(previous, *, binding, nonce, now=None):
    """Consume the latest reservation exactly once, without refund or reset."""
    index(previous)
    require(bool(previous["batches"]), "claim_unreserved")
    require(isinstance(binding, dict) and set(binding) == {"run_id", "activation_sha",
            "reservation_commit", "plan_sha256"}, "claim_binding")
    batch = previous["batches"][-1]
    require("claim" not in batch, "claim_already_consumed")
    require(binding["plan_sha256"] == batch["plan_hash"], "claim_plan")
    now = datetime.now(timezone.utc) if now is None else utc(now)
    result = json.loads(encode(previous))
    result["batches"][-1]["claim"] = {
        "run_id": binding["run_id"], "activation_sha": binding["activation_sha"],
        "reservation_commit": binding["reservation_commit"], "nonce": nonce,
        "claimed_at": now.isoformat()}
    index(result)
    return result

def verify_extension(previous, candidate, *, previous_commit=None):
    index(previous)
    index(candidate)
    a, b = previous["batches"], candidate["batches"]
    if len(b) == len(a) + 1:
        require(encode(b[:-1]) == encode(a) and "claim" not in b[-1] and "result" not in b[-1],
                "journal_not_append_only")
    elif a and len(b)==len(a) and "claim" in a[-1] and "result" not in a[-1] and "result" in b[-1]:
        require(encode(b[:-1])==encode(a[:-1])
                and encode({k:v for k,v in b[-1].items() if k!="result"})==encode(a[-1]),
                "journal_not_append_only")
        require(previous_commit is not None and b[-1]["result"]["claim_commit"]==previous_commit,
                "result_parent_binding")
    else:
        require(bool(a) and len(b) == len(a)
                and encode(b[:-1]) == encode(a[:-1]) and "claim" not in a[-1]
                and "claim" in b[-1] and "result" not in b[-1], "journal_not_append_only")
        require(encode({k:v for k,v in b[-1].items() if k != "claim"}) == encode(a[-1]),
                "journal_not_append_only")
        require(previous_commit is not None
                and b[-1]["claim"]["reservation_commit"] == previous_commit,
                "claim_parent_binding")
    return digest(encode(candidate))
