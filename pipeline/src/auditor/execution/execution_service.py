"""
Sequential execution of the exact reviewed batch.

The caller must validate authorization and consume a fresh durable claim
before invoking the internal executor. No CLI, credentials or retry logic.
"""

import math
from datetime import datetime, timezone

from auditor.auditor_utils import ValidationError, digest, encode, require, utc
from auditor.models.infrastructure import TransportPolicy
from auditor.models.wire import FAILURES, failure, receipt_usage_counts

from .attempt_ledger_storage import AttemptLedgerStorage

# Conservative spacing from completion, not start, avoids overlapping
# provider rolling windows even when the prior request takes time.


def _execute_attempt(ledger, prepared, *, post, experiment):
    """
    Reserve, normalize and account for one attempt; caller owns admission.

    This internal primitive has no authorization, network or retry capability
    of its own. Both synthetic fixtures and the reviewed batch use it.
    """
    h = ledger.reserve(prepared)
    try:
        raw = post(prepared)
        record = experiment.normalize(prepared, raw)
    except ValidationError as exc:
        code = str(exc)
        record = failure(
            prepared, code if code in FAILURES - {"not_run"} else "transport_unknown_outcome"
        )
    except Exception:
        record = failure(prepared, "transport_unknown_outcome")
    usage = record.get("usage")
    counts = receipt_usage_counts(prepared, usage) if usage is not None else None
    ledger.finish(
        h, status=record["status"], usage=counts, response_sha256=record.get("response_sha256")
    )
    receipt = next(row["receipt"] for row in ledger.snapshot() if row["request_sha256"] == h)
    return record, receipt["reservation_exceeded"]


def _execute_prepared(ledger, prepared, *, post, experiment, before_attempt, after_attempt):
    """Common attempt lifecycle; caller supplies admission and timing policy."""
    records = []
    for i, p in enumerate(prepared):
        if not before_attempt(i):
            break
        record, exceeded = _execute_attempt(ledger, p, post=post, experiment=experiment)
        records.append(record)
        after_attempt()
        if record["status"] != "provisional" or exceeded:
            break
    records.extend(failure(p, "not_run") for p in prepared[len(records) :])
    return records


class ExecutionService:
    """Execute a reviewed batch; admission and the durable claim are caller responsibilities."""

    def __init__(self, experiment, planning):
        self._experiment = experiment
        self._planning = planning

    def verify_plan(self, plan, prepared):
        policy = self._experiment.profile.policy
        expected = self._planning.build_experiment_plan(
            prepared,
            activation_id=plan["activation_id"],
            approval_ref=plan["approval_ref"],
            revision=plan["revision"],
            expires_at=plan["expires_at"],
            rights_ref=plan["rights_ref"],
        )
        require(encode(expected) == encode(plan), "academic_plan_binding")
        require(
            plan["provider_budgets"]
            == {
                policy.provider_id: {
                    "requests": policy.max_requests,
                    "tokens": policy.reserved_tokens,
                }
            }
            and policy.reserved_tokens <= policy.daily_tokens
            and all(a["reserved_tokens"] <= policy.minute_tokens for a in plan["attempts"]),
            "academic_transport_budget",
        )

    def execute_batch(
        self,
        plan,
        prepared,
        binding,
        ledger_path,
        *,
        post,
        clock,
        sleep,
        transport,
        mode="rehearsal",
    ):
        """
        Internal sequential executor; caller must first consume a fresh claim.

        The cross-run reservation holds the entire batch even if this process
        disappears. The local ledger is exclusive and never resumed for sends.
        The post callback is supplied only by the trusted entrypoint.
        """
        require(mode in ("rehearsal", "live"), "academic_execution_mode")
        require(type(transport) is TransportPolicy, "runtime_transport_policy")
        policy = self._experiment.profile.policy
        prepared = tuple(prepared)
        self.verify_plan(plan, prepared)
        require(binding["plan_sha256"] == digest(encode(plan)), "academic_transport_binding")
        by_hash = {p.identity["request_sha256"]: p for p in prepared}
        ordered = [by_hash[a["identity"]["request_sha256"]] for a in plan["attempts"]]
        ledger = AttemptLedgerStorage(
            ledger_path, plan, validate_plan=self._planning.validate_plan_schema, initialize=True
        )
        start = clock()
        require(math.isfinite(start), "academic_clock")
        last = start
        deadline = start + policy.max_batch_seconds

        def before_attempt(i):
            # No call if its worst-case transport duration would cross a deadline.
            # A skipped tail is held in the durable cross-run reservation.
            now = clock()
            if not math.isfinite(now) or now < last:
                return False
            if i:
                sleep(policy.spacing_seconds)
                after = clock()
                if not math.isfinite(after) or after < now + policy.spacing_seconds:
                    return False
                now = after
            return not (
                now + transport.attempt_seconds > deadline
                or (utc(plan["expires_at"]) - datetime.now(timezone.utc)).total_seconds()
                < transport.attempt_seconds
            )

        def after_attempt():
            nonlocal last
            last = clock()

        records = _execute_prepared(
            ledger,
            ordered,
            post=post,
            experiment=self._experiment,
            before_attempt=before_attempt,
            after_attempt=after_attempt,
        )
        require(len(records) == policy.max_requests, "academic_result_coverage")
        return {
            "mode": mode,
            "binding": binding,
            "records": records,
            "ledger": ledger.snapshot(),
            "canonical_changes": 0,
        }
