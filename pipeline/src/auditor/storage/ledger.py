"""
Offline reservation ledger for one explicitly approved, bounded review batch.

A local SQLite file is durable across processes using that same file, not
across disposable CI runners. This module never performs network I/O.
An approval reference is a record, not cryptographic authorization.
"""

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from auditor.models.integrity import HEX, digest, encode, require, utc
from auditor.models.journal import validate_batch_plan_schema
from auditor.models.wire import FAILURES

# Internal fail-closed contention bound for the exclusive local ledger.
# This is not a provider, experiment or deployment timing parameter.
SQLITE_LOCK_TIMEOUT_SECONDS = 5


class AttemptLedger:
    """One batch, one private persistent file; never recreate on recovery."""

    def __init__(self, path, approved_plan, *, initialize=False):
        validate_batch_plan_schema(approved_plan)
        self.path = Path(path).resolve()
        self.plan_sha256 = digest(encode(approved_plan))
        self.plan = encode(approved_plan).decode()
        self.expiry = utc(approved_plan["expires_at"])
        require(
            type(approved_plan.get("paid_budget")) is int and approved_plan["paid_budget"] == 0,
            "invalid_plan",
        )
        if initialize:
            # Exclusive file creation prevents overwriting or resetting a ledger.
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            with self.transaction(check=False) as db:
                db.execute("CREATE TABLE plan (hash TEXT PRIMARY KEY, body TEXT NOT NULL)")
                db.execute("INSERT INTO plan VALUES (?, ?)", (self.plan_sha256, self.plan))
                db.execute("""CREATE TABLE attempts (
                    request_hash TEXT PRIMARY KEY, identity TEXT NOT NULL,
                    provider TEXT NOT NULL, reserved_tokens INTEGER NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','reserved','finished','unknown')),
                    reserved_at TEXT, finished_at TEXT, receipt TEXT
                )""")
                for a in approved_plan["attempts"]:
                    i = a["identity"]
                    db.execute(
                        "INSERT INTO attempts VALUES (?, ?, ?, ?, 'pending', NULL, NULL, NULL)",
                        (
                            i["request_sha256"],
                            encode(i).decode(),
                            i["provider"],
                            a["reserved_tokens"],
                        ),
                    )
        with self.transaction():
            pass

    @contextmanager
    def transaction(self, check=True):
        # mode=rw fails if storage is missing; no implicit replacement.
        db = sqlite3.connect(
            self.path.as_uri() + "?mode=rw", uri=True, timeout=SQLITE_LOCK_TIMEOUT_SECONDS
        )
        try:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            if check:
                rows = db.execute("SELECT hash, body FROM plan").fetchall()
                require(rows == [(self.plan_sha256, self.plan)], "plan_binding")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def reserve(self, prepared):
        """Commit reservation before caller may send a request; never refund."""
        i = prepared.identity
        now = datetime.now(timezone.utc)
        require(now < self.expiry, "approval_expired")
        with self.transaction() as db:
            row = db.execute(
                "SELECT identity, status FROM attempts WHERE request_hash=?", (i["request_sha256"],)
            ).fetchone()
            require(row is not None and row[0] == encode(i).decode(), "unapproved_request")
            require(row[1] == "pending", "attempt_already_reserved")
            db.execute(
                "UPDATE attempts SET status='reserved', reserved_at=? WHERE request_hash=?",
                (now.isoformat(), i["request_sha256"]),
            )
        return i["request_sha256"]

    def finish(self, request_hash, *, status, usage=None, response_sha256=None):
        """Persist safe metadata only. Unknown outcomes are permanently held."""
        require(status == "provisional" or status in FAILURES - {"not_run"}, "invalid_outcome")
        if usage is not None:
            require(
                isinstance(usage, dict)
                and set(usage) == {"prompt_tokens", "completion_tokens", "total_tokens"}
                and all(type(n) is int and n >= 0 for n in usage.values())
                and usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"],
                "invalid_usage",
            )
        if status == "provisional":
            require(
                usage is not None
                and isinstance(response_sha256, str)
                and HEX.fullmatch(response_sha256),
                "missing_receipt",
            )
        elif response_sha256 is not None:
            require(
                isinstance(response_sha256, str) and HEX.fullmatch(response_sha256),
                "invalid_receipt",
            )
        with self.transaction() as db:
            row = db.execute(
                "SELECT status, reserved_tokens FROM attempts WHERE request_hash=?", (request_hash,)
            ).fetchone()
            require(row is not None and row[0] == "reserved", "attempt_not_reserved")
            over = usage is not None and usage["total_tokens"] > row[1]
            unknown = status == "transport_unknown_outcome"
            receipt = {
                "status": status,
                "usage": usage,
                "response_sha256": response_sha256,
                "reservation_exceeded": over,
            }
            db.execute(
                "UPDATE attempts SET status=?, finished_at=?, receipt=? WHERE request_hash=?",
                (
                    "unknown" if unknown else "finished",
                    datetime.now(timezone.utc).isoformat(),
                    encode(receipt).decode(),
                    request_hash,
                ),
            )
            # If reported accounting exceeds reservation, fail closed on every
            # remaining request; do not discard the overrun receipt.
            if over:
                db.execute("UPDATE attempts SET status='unknown' WHERE status='pending'")

    def snapshot(self):
        with self.transaction() as db:
            rows = db.execute(
                "SELECT request_hash, provider, reserved_tokens, status, reserved_at, finished_at, receipt FROM attempts ORDER BY request_hash"
            ).fetchall()
        import json

        return [
            {
                "request_sha256": h,
                "provider": p,
                "reserved_tokens": n,
                "status": s,
                "reserved_at": a,
                "finished_at": b,
                "receipt": json.loads(r) if r else None,
            }
            for h, p, n, s, a, b, r in rows
        ]
