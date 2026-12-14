"""Provider-neutral validation of receipt integrity and accounting."""

from dataclasses import dataclass

from auditor.models.catalog import Validator
from auditor.models.integrity import HEX, encode, require, utc
from auditor.models.wire import FAILURES


@dataclass(frozen=True)
class ReceiptContext:
    identity: dict
    validator: Validator
    primary_ids: tuple
    evidence_ids: tuple


RESULT_SCHEMA = "execution-results"
RESULT_VERSION = 2
RESULT_FIELDS = {"mode", "binding", "records", "ledger", "canonical_changes"}
MAX_RESULT_BYTES = 100_000
BINDING = {"run_id", "activation_sha", "reservation_commit", "plan_sha256", "claim_commit"}
LEDGER_FIELDS = {
    "request_sha256",
    "provider",
    "reserved_tokens",
    "status",
    "reserved_at",
    "finished_at",
    "receipt",
}
COUNTS = {"prompt_tokens", "completion_tokens", "total_tokens"}


def result_envelope(result):
    """Build the current envelope; the caller must validate the execution mode."""
    require(isinstance(result, dict) and set(result) == RESULT_FIELDS, "result_schema")
    return {"schema": RESULT_SCHEMA, "version": RESULT_VERSION, **result}


def validate_result_schema(bundle):
    require(
        isinstance(bundle, dict)
        and set(bundle) == RESULT_FIELDS | {"schema", "version"}
        and bundle.get("schema") == RESULT_SCHEMA
        and type(bundle.get("version")) is int
        and bundle["version"] == RESULT_VERSION,
        "result_schema",
    )
    return bundle


def validate_receipt(
    bundle,
    batch,
    claim_commit,
    *,
    mode,
    scope,
    prepared_for,
    validate_decision,
    usage_counts,
    expected_count=None,
    ordered=False,
    allow_initial_not_run=False,
    strict_expiry=False,
    min_spacing=0,
):
    validate_result_schema(bundle)
    require(
        bundle["mode"] == mode
        and type(bundle["canonical_changes"]) is int
        and bundle["canonical_changes"] == 0,
        "result_mock_only",
    )
    require(
        "claim" in batch and isinstance(claim_commit, str) and HEX.fullmatch(claim_commit),
        "result_claim",
    )
    claim = batch["claim"]
    expected = {
        "run_id": claim["run_id"],
        "activation_sha": claim["activation_sha"],
        "reservation_commit": claim["reservation_commit"],
        "plan_sha256": batch["plan_sha256"],
        "claim_commit": claim_commit,
    }
    require(bundle["binding"] == expected, "result_binding")
    attempts = {a["identity"]["request_sha256"]: a for a in batch["attempts"]}
    require(all(a["identity"]["scope"] == scope for a in attempts.values()), "result_mock_only")
    if expected_count is not None:
        require(len(attempts) == expected_count, "result_coverage")
    require(
        isinstance(bundle["records"], list)
        and isinstance(bundle["ledger"], list)
        and len(bundle["records"]) == len(bundle["ledger"]) == len(attempts),
        "result_coverage",
    )
    if ordered:
        require(
            all(
                isinstance(r, dict) and isinstance(r.get("identity"), dict)
                for r in bundle["records"]
            )
            and [r["identity"].get("request_sha256") for r in bundle["records"]]
            == [a["identity"]["request_sha256"] for a in batch["attempts"]],
            "result_order",
        )
    rows = {}
    for row in bundle["ledger"]:
        require(isinstance(row, dict) and set(row) == LEDGER_FIELDS, "result_ledger")
        key = row["request_sha256"]
        require(key in attempts and key not in rows, "result_coverage")
        a = attempts[key]
        require(
            row["provider"] == a["identity"]["provider"]
            and row["reserved_tokens"] == a["reserved_tokens"]
            and type(row["reserved_tokens"]) is int,
            "result_ledger",
        )
        rows[key] = row
    seen = set()
    reported = 0
    attempted = 0
    complete = 0
    unknown = 0
    overruns = 0
    stopped = False
    last_finished = None
    for record in bundle["records"]:
        require(
            isinstance(record, dict) and isinstance(record.get("identity"), dict), "result_record"
        )
        key = record["identity"].get("request_sha256")
        require(key in attempts and key not in seen, "result_coverage")
        seen.add(key)
        identity = attempts[key]["identity"]
        p = prepared_for(identity)
        require(identity == record["identity"] == p.identity, "result_identity")
        row = rows[key]
        status = record.get("status")
        receipt = row["receipt"]
        if status == "not_run":
            require(
                set(record) == {"identity", "status"}
                and receipt is None
                and row["status"] in ("pending", "unknown")
                and row["reserved_at"] is None
                and row["finished_at"] is None
                and (stopped or allow_initial_not_run),
                "result_not_run",
            )
            stopped = True
            continue
        require(not stopped and status in FAILURES | {"provisional"}, "result_sequence")
        require(
            row["status"] == ("unknown" if status == "transport_unknown_outcome" else "finished")
            and isinstance(receipt, dict)
            and set(receipt) == {"status", "usage", "response_sha256", "reservation_exceeded"}
            and receipt["status"] == status,
            "result_receipt",
        )
        require(
            utc(claim["claimed_at"]) <= utc(row["reserved_at"]) < utc(batch["expires_at"])
            and utc(row["reserved_at"]) <= utc(row["finished_at"]),
            "result_time",
        )
        if strict_expiry:
            require(utc(row["finished_at"]) < utc(batch["expires_at"]), "result_live_expiry")
        if min_spacing and last_finished is not None:
            require(
                (utc(row["reserved_at"]) - last_finished).total_seconds() >= min_spacing,
                "result_live_spacing",
            )
        last_finished = utc(row["finished_at"])
        attempted += 1
        if status == "provisional":
            require(
                set(record) == {"identity", "status", "decision", "usage", "response_sha256"},
                "result_record",
            )
            validate_decision(p, record["decision"])
            require(
                isinstance(record["response_sha256"], str)
                and HEX.fullmatch(record["response_sha256"])
                and record["response_sha256"] == receipt["response_sha256"],
                "result_digest",
            )
            usage = record["usage"]
            counts = usage_counts(p, usage)
            require(
                all(type(n) is int and n >= 0 for n in counts.values())
                and counts["total_tokens"] == counts["prompt_tokens"] + counts["completion_tokens"]
                and counts == receipt["usage"],
                "result_usage",
            )
            over = counts["total_tokens"] > row["reserved_tokens"]
            reported += counts["total_tokens"]
            complete += 1
        else:
            require(
                set(record) == {"identity", "status"}
                and receipt["usage"] is None
                and receipt["response_sha256"] is None,
                "result_failure",
            )
            unknown += 1
            over = False
        require(receipt["reservation_exceeded"] is over, "result_overrun")
        overruns += int(over)
        stopped = status != "provisional" or over
    require(seen == set(attempts), "result_coverage")
    require(len(encode(bundle)) <= MAX_RESULT_BYTES, "result_size")
    return {
        "attempts": len(attempts),
        "attempted": attempted,
        "provisional": complete,
        "not_run": len(attempts) - attempted,
        "usage_unknown": unknown,
        "reported_tokens": reported,
        "reserved_tokens": sum(a["reserved_tokens"] for a in attempts.values()),
        "overruns": overruns,
    }
