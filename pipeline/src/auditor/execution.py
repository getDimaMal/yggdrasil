"""Offline execution gate and mock batch executor (YGG-046).

This module deliberately has no HTTP client, credentials, workflow entry
point or live execution mode. The controller and event reader must later
authenticate actual GitHub metadata; caller-supplied values are not proof.
"""
from datetime import datetime, timezone

from auditor.adapters import (FAILURES, PROVIDERS, ValidationError, digest, encode,
                             failure, normalize, prepare_synthetic)
from auditor.journal import index
from auditor.ledger import Ledger, HEX, require, utc

REPOSITORY = "getDimaMal/yggdrasil"
BRANCH = "refs/heads/feature/ai-auditor/ygg-046-multi-agent-validation"
ACTOR = "getDimaMal"
EVENT_FIELDS = {"repository", "ref", "actor", "event_name", "run_attempt",
                "before", "after", "message", "run_id"}

def activation_message(plan, reservation_commit):
    return "Authorize auditor batch " + plan["activation_id"] + " " + \
           digest(encode(plan)) + " " + reservation_commit

def validate_reservation_binding(plan, journal_snapshot, reservation_commit,
                                 activation_sha, event, *, now=None):
    """Validate metadata binding only; never an execution authorization.

    Inputs representing the event and snapshot must originate from trusted
    runtime/controller readers in production, not editable workflow inputs.
    """
    require(isinstance(event, dict) and set(event) == EVENT_FIELDS, "gate_event")
    require(all(isinstance(s, str) and HEX.fullmatch(s) for s in
                (reservation_commit, activation_sha, plan["revision"])), "gate_sha")
    require(isinstance(event["run_id"], str) and event["run_id"].isascii()
            and event["run_id"].isdigit() and 0 < len(event["run_id"]) <= 24
            and event["run_id"][0] != "0", "gate_run_id")
    require(event["repository"] == REPOSITORY and event["ref"] == BRANCH
            and event["actor"] == ACTOR and event["event_name"] == "push"
            and type(event["run_attempt"]) is int and event["run_attempt"] == 1,
            "gate_event")
    require(event["before"] == plan["revision"] and event["after"] == activation_sha
            and activation_sha != plan["revision"], "gate_revision")
    require(event["message"] == activation_message(plan, reservation_commit),
            "gate_message")
    head, state = journal_snapshot
    require(head == reservation_commit, "gate_journal_head")
    index(state)
    require(bool(state["batches"]), "gate_unreserved")
    b = state["batches"][-1]
    require("claim" not in b, "claim_already_consumed")
    require(b["plan_hash"] == digest(encode(plan))
            and b["activation_id"] == plan["activation_id"]
            and b["revision"] == plan["revision"]
            and b["expires_at"] == plan["expires_at"]
            and encode(b["attempts"]) == encode(plan["attempts"]),
            "gate_reservation_binding")
    now = datetime.now(timezone.utc) if now is None else utc(now)
    require(utc(b["reserved_at"]) <= now < utc(plan["expires_at"]), "gate_expiry")
    return {"run_id":event["run_id"], "activation_sha":activation_sha,
            "reservation_commit":reservation_commit, "plan_sha256":digest(encode(plan))}

def validate_gate(plan, prepared, journal_snapshot, reservation_commit,
                  activation_sha, event, *, now=None):
    """Synthetic execution boundary; academic calls remain disabled."""
    binding = validate_reservation_binding(plan, journal_snapshot, reservation_commit,
                                           activation_sha, event, now=now)
    # The only executable scope at present is a regenerated synthetic mock.
    require(plan["scope"] == "synthetic", "live_execution_disabled")
    require(0 < len(prepared) <= len(PROVIDERS), "gate_batch_size")
    for p in prepared:
        require(p == prepare_synthetic(p.provider.validator_id), "gate_prepared")
    expected = sorted((p.identity for p in prepared), key=lambda i:i["request_sha256"])
    require(encode(expected) == encode([a["identity"] for a in plan["attempts"]]),
            "gate_request_set")
    return binding

def simulate_batch(*, plan, prepared, journal_snapshot, reservation_commit,
                   activation_sha, event, ledger_path, mock_transport):
    """Run synthetic fixtures only; never retry or continue after uncertainty.

    The injected callback must be an offline fixture. No live adapter is
    supplied. The exclusive local ledger prevents re-entry on this path;
    production cross-run exactly-once launch is NOT established here.
    """
    binding = validate_gate(plan, prepared, journal_snapshot, reservation_commit,
                            activation_sha, event)
    return _simulate_claimed(plan, prepared, binding, ledger_path, mock_transport)

def _simulate_claimed(plan, prepared, binding, ledger_path, mock_transport):
    """Internal offline fixture executor; no public claim receipt entry point."""
    ledger = Ledger(ledger_path, plan, initialize=True)
    records = []
    for p in prepared:
        h = ledger.reserve(p)
        try:
            raw = mock_transport(p)
        except ValidationError as exc:
            code = str(exc)
            r = failure(p, code if code in FAILURES - {"not_run"} else "transport_unknown_outcome")
        except Exception:
            r = failure(p, "transport_unknown_outcome")
        else:
            try:
                r = normalize(p, raw)
            except ValidationError as exc:
                code = str(exc)
                r = failure(p, code if code in FAILURES else "invalid_response")
        usage = r.get("usage")
        counts = {k:usage[k] for k in ("prompt_tokens","completion_tokens","total_tokens")} if usage else None
        ledger.finish(h, status=r["status"], usage=counts,
                      response_sha256=r.get("response_sha256"))
        records.append(r)
        receipt = next(x["receipt"] for x in ledger.snapshot() if x["request_sha256"] == h)
        if r["status"] != "provisional" or receipt["reservation_exceeded"]:
            break
    attempted = {r["identity"]["request_sha256"] for r in records}
    records.extend(failure(p,"not_run") for p in prepared
                   if p.identity["request_sha256"] not in attempted)
    return {"mode":"offline_mock", "binding":binding, "records":records,
            "ledger":ledger.snapshot(), "canonical_changes":0}
