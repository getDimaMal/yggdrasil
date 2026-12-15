"""
Offline append-only batch reservation state for a trusted Git controller.

The controller must read the current protected remote ref and publish the
next snapshot via an atomic compare-and-swap before authorizing one run.
No network, GitHub secrets, live execution or automatic retries here.
"""

import json
from datetime import datetime, timezone
from enum import Enum

from ..auditor_utils import HEX, ID, digest, encode, positive, require, utc
from ..models.experiment_model import MAX_BATCH_REQUESTS

SCHEMA = "reservation-journal"
VERSION = 2
BATCH_PLAN_SCHEMA = "batch-plan"
BATCH_PLAN_VERSION = 1
BATCH_PLAN_FIELDS = {
    "schema",
    "version",
    "activation_id",
    "approval_ref",
    "rights_ref",
    "revision",
    "expires_at",
    "paid_budget",
    "scope",
    "provider_budgets",
    "attempts",
}
IDENTITY = {
    "protocol_id",
    "protocol_sha256",
    "scope",
    "task_id",
    "source_sha256",
    "tasks_sha256",
    "payload_sha256",
    "validator_id",
    "provider",
    "model",
    "request_sha256",
}

OBSERVATION_FIELDS = {
    "repository",
    "workflow",
    "workflow_id",
    "workflow_name",
    "run_id",
    "job_id",
    "job",
    "run_attempt",
    "event",
    "branch",
    "head_sha",
    "activation_sha",
    "workflow_status",
    "job_status",
    "workflow_conclusion",
    "job_conclusion",
}


OBSERVATION_STATUS_FIELDS = {
    "workflow_status",
    "job_status",
    "workflow_conclusion",
    "job_conclusion",
}
TERMINAL_CONCLUSIONS = ("success", "failure", "cancelled", "timed_out")


def validate_terminal_observation(observation):
    """Recognize only explicit completed run and job states."""
    require(
        isinstance(observation, dict)
        and set(observation) == OBSERVATION_FIELDS
        and observation["workflow_status"] == observation["job_status"] == "completed"
        and observation["workflow_conclusion"] in TERMINAL_CONCLUSIONS
        and observation["job_conclusion"] in TERMINAL_CONCLUSIONS,
        "controller_observed_status",
    )


def validate_closure_observation(claim, observation):
    """Persisted closure evidence must belong to exactly the consumed claim."""
    validate_terminal_observation(observation)
    initial = claim.get("observation")
    require(
        isinstance(initial, dict)
        and set(initial) == OBSERVATION_FIELDS
        and all(
            type(initial[k]) is type(observation[k]) and initial[k] == observation[k]
            for k in OBSERVATION_FIELDS - OBSERVATION_STATUS_FIELDS
        ),
        "controller_observed_job_changed",
    )


def validate_batch_plan_schema(plan):
    """Validate the single current batch envelope; not execution authority."""
    require(
        isinstance(plan, dict)
        and set(plan) == BATCH_PLAN_FIELDS
        and plan["schema"] == BATCH_PLAN_SCHEMA
        and type(plan["version"]) is int
        and plan["version"] == BATCH_PLAN_VERSION,
        "invalid_plan",
    )
    return plan


def create_initial_state():
    """Only for explicit first-time initialization, never missing-state recovery."""
    return {"schema": SCHEMA, "version": VERSION, "batches": []}


def _build_semantic_key(i):
    # Exclude activation ID, revision and transport/request parameters so
    # changing those cannot silently repeat an already reserved comparison.
    return digest(
        encode(
            {
                k: i[k]
                for k in (
                    "protocol_id",
                    "protocol_sha256",
                    "scope",
                    "task_id",
                    "source_sha256",
                    "tasks_sha256",
                    "payload_sha256",
                    "validator_id",
                    "model",
                )
            }
        )
    )


def validate_identity_shape(i):
    require(isinstance(i, dict) and set(i) == IDENTITY, "journal_identity")
    require(isinstance(i["task_id"], str) and ID.fullmatch(i["task_id"]), "journal_task")
    for k in ("protocol_sha256", "payload_sha256", "request_sha256"):
        require(isinstance(i[k], str) and HEX.fullmatch(i[k]), "journal_digest")


class JournalState(Enum):
    """Derived lifecycle states; never serialized as a second source of truth."""

    UNRESERVED = "unreserved"
    RESERVED = "reserved"
    ACTIVATED = "activated"
    CLAIMED = "claimed"
    RESULT_RECORDED = "result_recorded"
    CLOSED = "closed"
    FINALIZED = "finalized"


def get_batch_state(batch):
    """Classify a batch after its snapshot has passed index_state."""
    if "result" in batch:
        return JournalState.RESULT_RECORDED
    if "closure" in batch:
        return JournalState.CLOSED
    if "claim" in batch:
        return JournalState.CLAIMED
    return JournalState.RESERVED


def get_journal_state(state, *, activation_present=False, finalized=False):
    """Project validated journal data and verified Git facts, not execution authority."""
    batches = state["batches"]
    current = get_batch_state(batches[-1]) if batches else JournalState.UNRESERVED
    if finalized:
        require(
            len(batches) == 1 and is_terminal(batches[0]) and not activation_present,
            "store_finalized_state",
        )
        return JournalState.FINALIZED
    if activation_present and current is JournalState.RESERVED:
        return JournalState.ACTIVATED
    return current


def is_terminal(batch):
    return get_batch_state(batch) in {JournalState.RESULT_RECORDED, JournalState.CLOSED}


def index_state(state, *, identity_check):
    """Validate metadata-only snapshots; reject duplicate and malformed history."""
    require(
        isinstance(state, dict)
        and set(state) == {"schema", "version", "batches"}
        and state["schema"] == SCHEMA
        and type(state["version"]) is int
        and state["version"] == VERSION
        and isinstance(state["batches"], list),
        "journal_schema",
    )
    activations, requests, semantic = set(), set(), set()
    run_ids, nonces, job_ids = set(), set(), set()
    for batch in state["batches"]:
        require(
            isinstance(batch, dict)
            and set(batch)
            in (
                {
                    "plan_sha256",
                    "activation_id",
                    "revision",
                    "reserved_at",
                    "expires_at",
                    "attempts",
                },
                {
                    "plan_sha256",
                    "activation_id",
                    "revision",
                    "reserved_at",
                    "expires_at",
                    "attempts",
                    "claim",
                },
                {
                    "plan_sha256",
                    "activation_id",
                    "revision",
                    "reserved_at",
                    "expires_at",
                    "attempts",
                    "claim",
                    "result",
                },
                {
                    "plan_sha256",
                    "activation_id",
                    "revision",
                    "reserved_at",
                    "expires_at",
                    "attempts",
                    "closure",
                },
                {
                    "plan_sha256",
                    "activation_id",
                    "revision",
                    "reserved_at",
                    "expires_at",
                    "attempts",
                    "claim",
                    "closure",
                },
            ),
            "journal_batch",
        )
        for k in ("plan_sha256", "revision"):
            require(isinstance(batch[k], str) and HEX.fullmatch(batch[k]), "journal_digest")
        aid = batch["activation_id"]
        require(
            isinstance(aid, str) and ID.fullmatch(aid) and aid not in activations,
            "activation_reused",
        )
        activations.add(aid)
        require(utc(batch["reserved_at"]) < utc(batch["expires_at"]), "journal_expiry")
        if "claim" in batch:
            c = batch["claim"]
            fields = {"reservation_commit", "activation_sha", "run_id", "nonce", "claimed_at"}
            require(
                isinstance(c, dict) and set(c) in (fields, fields | {"observation"}), "claim_schema"
            )
            for k in ("reservation_commit", "activation_sha", "nonce"):
                require(isinstance(c[k], str) and HEX.fullmatch(c[k]), "claim_digest")
            run = c["run_id"]
            require(
                isinstance(run, str)
                and run.isascii()
                and run.isdigit()
                and 0 < len(run) <= 24
                and run[0] != "0"
                and run not in run_ids,
                "claim_run_id",
            )
            require(
                c["nonce"] not in nonces and c["activation_sha"] != batch["revision"],
                "claim_reused",
            )
            require(
                utc(batch["reserved_at"]) <= utc(c["claimed_at"]) < utc(batch["expires_at"]),
                "claim_expiry",
            )
            run_ids.add(run)
            nonces.add(c["nonce"])
            if "observation" in c:
                o = c["observation"]
                require(
                    isinstance(o, dict)
                    and set(o) == OBSERVATION_FIELDS
                    and o["run_id"] == run
                    and o["head_sha"] == o["activation_sha"] == c["activation_sha"]
                    and all(
                        isinstance(o[k], str) and bool(o[k])
                        for k in OBSERVATION_FIELDS
                        - {"workflow_id", "run_attempt", "workflow_conclusion", "job_conclusion"}
                    )
                    and positive(o["workflow_id"])
                    and type(o["run_attempt"]) is int
                    and o["run_attempt"] == 1
                    and o["workflow_status"] == o["job_status"] == "in_progress"
                    and o["workflow_conclusion"] is None
                    and o["job_conclusion"] is None,
                    "claim_observation",
                )
                job = o["job_id"]
                require(
                    job.isascii()
                    and job.isdigit()
                    and 0 < len(job) <= 24
                    and job[0] != "0"
                    and job not in job_ids,
                    "claim_job_id",
                )
                job_ids.add(job)
        require(
            isinstance(batch["attempts"], list)
            and 0 < len(batch["attempts"]) <= MAX_BATCH_REQUESTS,
            "journal_attempts",
        )
        for attempt in batch["attempts"]:
            require(
                isinstance(attempt, dict)
                and set(attempt) == {"identity", "reserved_tokens"}
                and positive(attempt["reserved_tokens"]),
                "journal_attempt",
            )
            i = attempt["identity"]
            validate_identity_shape(i)
            identity_check(i)
            key = _build_semantic_key(i)
            require(
                i["request_sha256"] not in requests and key not in semantic,
                "cross_activation_duplicate",
            )
            requests.add(i["request_sha256"])
            semantic.add(key)
        if "closure" in batch:
            c = batch["closure"]
            require(
                isinstance(c, dict)
                and set(c) in ({"reason", "closed_at"}, {"reason", "closed_at", "observation"})
                and c["reason"] in ("expired", "interrupted", "unknown_outcome"),
                "journal_closure",
            )
            closed = utc(c["closed_at"])
            require(closed >= utc(batch["reserved_at"]), "journal_closure_time")
            if "claim" in batch:
                require(
                    c["reason"] in ("interrupted", "unknown_outcome")
                    and closed >= utc(batch["claim"]["claimed_at"]),
                    "journal_closure_claim",
                )
                if "observation" in c:
                    require(c["reason"] == "unknown_outcome", "journal_closure_claim")
                    validate_closure_observation(batch["claim"], c["observation"])
                else:
                    # Without observed termination, retain the expiry barrier.
                    require(closed >= utc(batch["expires_at"]), "journal_closure_claim")
            else:
                require(
                    c["reason"] != "unknown_outcome" and "observation" not in c,
                    "journal_closure_unclaimed",
                )
                if c["reason"] == "expired":
                    require(closed >= utc(batch["expires_at"]), "journal_closure_expiry")
        if "result" in batch:
            r = batch["result"]
            require(
                isinstance(r, dict)
                and set(r) == {"claim_commit", "bundle_sha256", "recorded_at", "totals"}
                and "claim" in batch,
                "journal_result",
            )
            require(
                all(
                    isinstance(r[k], str) and HEX.fullmatch(r[k])
                    for k in ("claim_commit", "bundle_sha256")
                ),
                "journal_result",
            )
            require(
                utc(r["recorded_at"]) >= utc(batch["claim"]["claimed_at"])
                and len({a["identity"]["scope"] for a in batch["attempts"]}) == 1,
                "journal_result",
            )
            totals = r["totals"]
            require(
                isinstance(totals, dict)
                and set(totals)
                == {
                    "attempts",
                    "attempted",
                    "provisional",
                    "not_run",
                    "usage_unknown",
                    "reported_tokens",
                    "reserved_tokens",
                    "overruns",
                }
                and all(type(n) is int and n >= 0 for n in totals.values())
                and totals["attempts"] == len(batch["attempts"])
                and totals["attempted"] + totals["not_run"] == totals["attempts"]
                and totals["provisional"] + totals["usage_unknown"] == totals["attempted"]
                and totals["reserved_tokens"]
                == sum(a["reserved_tokens"] for a in batch["attempts"])
                and totals["overruns"] <= totals["provisional"],
                "journal_result_totals",
            )
    for previous, following in zip(state["batches"], state["batches"][1:]):
        require(is_terminal(previous), "journal_batch_unfinished")
        ended = (
            previous["result"]["recorded_at"]
            if "result" in previous
            else previous["closure"]["closed_at"]
        )
        require(utc(following["reserved_at"]) >= utc(ended), "journal_batch_order")
    return activations, requests, semantic


def append_validated_plan(previous, plan, *, identity_check, now=None):
    """Metadata transition only; caller must independently validate exact plan."""
    validate_batch_plan_schema(plan)
    activations, requests, semantic = index_state(previous, identity_check=identity_check)
    now = datetime.now(timezone.utc) if now is None else utc(now)
    require(now < utc(plan["expires_at"]), "approval_expired")
    require(plan["activation_id"] not in activations, "activation_reused")
    for a in plan["attempts"]:
        i = a["identity"]
        validate_identity_shape(i)
        identity_check(i)
        require(
            i["request_sha256"] not in requests and _build_semantic_key(i) not in semantic,
            "cross_activation_duplicate",
        )
    # Replay diagnostics remain precise; a different request still cannot
    # open a second batch until the first reaches a terminal state.
    require(
        not previous["batches"] or is_terminal(previous["batches"][-1]), "journal_batch_unfinished"
    )
    record = {
        "plan_sha256": digest(encode(plan)),
        "activation_id": plan["activation_id"],
        "revision": plan["revision"],
        "reserved_at": now.isoformat(),
        "expires_at": plan["expires_at"],
        "attempts": plan["attempts"],
    }
    # Return detached, canonical JSON; no raw prompts, source text or credentials.
    result = json.loads(
        encode({"schema": SCHEMA, "version": VERSION, "batches": previous["batches"] + [record]})
    )
    index_state(result, identity_check=identity_check)
    return result


def claim_batch(previous, *, binding, nonce, identity_check, now=None, observation=None):
    """Consume the latest reservation exactly once, without refund or reset."""
    index_state(previous, identity_check=identity_check)
    require(bool(previous["batches"]), "claim_unreserved")
    require(
        isinstance(binding, dict)
        and set(binding) == {"run_id", "activation_sha", "reservation_commit", "plan_sha256"},
        "claim_binding",
    )
    batch = previous["batches"][-1]
    require(get_batch_state(batch) is JournalState.RESERVED, "claim_already_consumed")
    require(binding["plan_sha256"] == batch["plan_sha256"], "claim_plan")
    now = datetime.now(timezone.utc) if now is None else utc(now)
    result = json.loads(encode(previous))
    result["batches"][-1]["claim"] = {
        "run_id": binding["run_id"],
        "activation_sha": binding["activation_sha"],
        "reservation_commit": binding["reservation_commit"],
        "nonce": nonce,
        "claimed_at": now.isoformat(),
    }
    if observation is not None:
        result["batches"][-1]["claim"]["observation"] = json.loads(encode(observation))
    index_state(result, identity_check=identity_check)
    return result


def close_batch(previous, *, reason, identity_check, now=None, observation=None):
    """Explicit terminal metadata; every reserved identity and token stays held."""
    index_state(previous, identity_check=identity_check)
    require(
        bool(previous["batches"]) and not is_terminal(previous["batches"][-1]),
        "journal_batch_terminal",
    )
    now = datetime.now(timezone.utc) if now is None else utc(now)
    candidate = json.loads(encode(previous))
    candidate["batches"][-1]["closure"] = {"reason": reason, "closed_at": now.isoformat()}
    if observation is not None:
        candidate["batches"][-1]["closure"]["observation"] = json.loads(encode(observation))
    index_state(candidate, identity_check=identity_check)
    return candidate


def require_claimed_batch(state):
    """Select the batch eligible for recording a result, not a grant of authority."""
    require(bool(state["batches"]), "result_claim")
    require(get_journal_state(state) is JournalState.CLAIMED, "result_already_finalized")
    return state["batches"][-1]


def record_result(previous, pointer, *, identity_check, previous_commit):
    """Append a verified result pointer; preserve the complete prior snapshot."""
    require_claimed_batch(previous)
    candidate = json.loads(encode(previous))
    candidate["batches"][-1]["result"] = json.loads(encode(pointer))
    verify_transition(
        previous, candidate, identity_check=identity_check, previous_commit=previous_commit
    )
    return candidate


def verify_transition(previous, candidate, *, identity_check, previous_commit=None):
    index_state(previous, identity_check=identity_check)
    index_state(candidate, identity_check=identity_check)
    a, b = previous["batches"], candidate["batches"]
    before = get_journal_state(previous)
    after = get_journal_state(candidate)
    if len(b) == len(a) + 1:
        require(
            (not a or is_terminal(a[-1]))
            and encode(b[:-1]) == encode(a)
            and after is JournalState.RESERVED,
            "journal_not_append_only",
        )
    elif (
        a
        and len(b) == len(a)
        and before in {JournalState.RESERVED, JournalState.CLAIMED}
        and after is JournalState.CLOSED
    ):
        require(
            encode(b[:-1]) == encode(a[:-1])
            and encode({k: v for k, v in b[-1].items() if k != "closure"}) == encode(a[-1]),
            "journal_not_append_only",
        )
        require(
            previous_commit is not None and HEX.fullmatch(previous_commit), "closure_parent_binding"
        )
    elif (
        before is JournalState.CLAIMED
        and after is JournalState.RESULT_RECORDED
        and len(b) == len(a)
    ):
        require(
            encode(b[:-1]) == encode(a[:-1])
            and encode({k: v for k, v in b[-1].items() if k != "result"}) == encode(a[-1]),
            "journal_not_append_only",
        )
        require(
            previous_commit is not None and b[-1]["result"]["claim_commit"] == previous_commit,
            "result_parent_binding",
        )
    else:
        require(
            bool(a)
            and len(b) == len(a)
            and encode(b[:-1]) == encode(a[:-1])
            and before is JournalState.RESERVED
            and after is JournalState.CLAIMED,
            "journal_not_append_only",
        )
        require(
            encode({k: v for k, v in b[-1].items() if k != "claim"}) == encode(a[-1]),
            "journal_not_append_only",
        )
        require(
            previous_commit is not None and b[-1]["claim"]["reservation_commit"] == previous_commit,
            "claim_parent_binding",
        )
    return digest(encode(candidate))
