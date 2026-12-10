"""Offline reservation ledger for one explicitly approved, bounded review batch.

A local SQLite file is durable across processes using that same file, not
across disposable CI runners. This module never performs network I/O.
An approval reference is a record, not cryptographic authorization.
"""
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from auditor.adapters import HISTORICAL_VALIDATORS, REQUEST_LIMIT, FAILURES, ValidationError, encode, digest

HEX = re.compile(r"[0-9a-f]{64}")
ID = re.compile(r"[A-Za-z0-9_.:-]{1,160}")

def require(condition, code):
    if not condition:
        raise ValidationError(code)

def utc(value):
    try:
        d = datetime.fromisoformat(value)
        if d.tzinfo is None:
            raise ValueError()
        return d.astimezone(timezone.utc)
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("invalid_expiry") from None

def positive(n):
    return type(n) is int and n > 0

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
        require(p.validator == HISTORICAL_VALIDATORS.get(p.validator.id), "validator_configuration")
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

class Ledger:
    """One batch, one private persistent file; never recreate on recovery."""

    def __init__(self, path, approved_plan, *, initialize=False):
        self.path = Path(path).resolve()
        self.plan_hash = digest(encode(approved_plan))
        self.plan = encode(approved_plan).decode()
        self.expiry = utc(approved_plan["expires_at"])
        require(approved_plan.get("schema") == "yggdrasil-batch-reservation-v1"
                and type(approved_plan.get("paid_budget")) is int
                and approved_plan["paid_budget"] == 0, "invalid_plan")
        if initialize:
            # Exclusive file creation prevents overwriting or resetting a ledger.
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            with self.transaction(check=False) as db:
                db.execute("CREATE TABLE plan (hash TEXT PRIMARY KEY, body TEXT NOT NULL)")
                db.execute("INSERT INTO plan VALUES (?, ?)", (self.plan_hash, self.plan))
                db.execute("""CREATE TABLE attempts (
                    request_hash TEXT PRIMARY KEY, identity TEXT NOT NULL,
                    provider TEXT NOT NULL, reserved_tokens INTEGER NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','reserved','finished','unknown')),
                    reserved_at TEXT, finished_at TEXT, receipt TEXT
                )""")
                for a in approved_plan["attempts"]:
                    i = a["identity"]
                    db.execute("INSERT INTO attempts VALUES (?, ?, ?, ?, 'pending', NULL, NULL, NULL)",
                               (i["request_sha256"], encode(i).decode(), i["provider"], a["reserved_tokens"]))
        with self.transaction():
            pass

    @contextmanager
    def transaction(self, check=True):
        # mode=rw fails if storage is missing; no implicit replacement.
        db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=5)
        try:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            if check:
                rows = db.execute("SELECT hash, body FROM plan").fetchall()
                require(rows == [(self.plan_hash, self.plan)], "plan_binding")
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
            row = db.execute("SELECT identity, status FROM attempts WHERE request_hash=?",
                             (i["request_sha256"],)).fetchone()
            require(row is not None and row[0] == encode(i).decode(), "unapproved_request")
            require(row[1] == "pending", "attempt_already_reserved")
            db.execute("UPDATE attempts SET status='reserved', reserved_at=? WHERE request_hash=?",
                       (now.isoformat(), i["request_sha256"]))
        return i["request_sha256"]

    def finish(self, request_hash, *, status, usage=None, response_sha256=None):
        """Persist safe metadata only. Unknown outcomes are permanently held."""
        require(status == "provisional" or status in FAILURES - {"not_run"}, "invalid_outcome")
        if usage is not None:
            require(isinstance(usage, dict) and set(usage) == {"prompt_tokens", "completion_tokens", "total_tokens"}
                    and all(type(n) is int and n >= 0 for n in usage.values())
                    and usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"],
                    "invalid_usage")
        if status == "provisional":
            require(usage is not None and isinstance(response_sha256, str)
                    and HEX.fullmatch(response_sha256), "missing_receipt")
        elif response_sha256 is not None:
            require(isinstance(response_sha256, str) and HEX.fullmatch(response_sha256), "invalid_receipt")
        with self.transaction() as db:
            row = db.execute("SELECT status, reserved_tokens FROM attempts WHERE request_hash=?", (request_hash,)).fetchone()
            require(row is not None and row[0] == "reserved", "attempt_not_reserved")
            over = usage is not None and usage["total_tokens"] > row[1]
            unknown = status == "transport_unknown_outcome"
            receipt = {"status": status, "usage": usage, "response_sha256": response_sha256,
                       "reservation_exceeded": over}
            db.execute("UPDATE attempts SET status=?, finished_at=?, receipt=? WHERE request_hash=?",
                       ("unknown" if unknown else "finished", datetime.now(timezone.utc).isoformat(),
                        encode(receipt).decode(), request_hash))
            # If reported accounting exceeds reservation, fail closed on every
            # remaining request; do not discard the overrun receipt.
            if over:
                db.execute("UPDATE attempts SET status='unknown' WHERE status='pending'")

    def snapshot(self):
        with self.transaction() as db:
            rows = db.execute("SELECT request_hash, provider, reserved_tokens, status, reserved_at, finished_at, receipt FROM attempts ORDER BY request_hash").fetchall()
        import json
        return [{"request_sha256": h, "provider": p, "reserved_tokens": n,
                 "status": s, "reserved_at": a, "finished_at": b,
                 "receipt": json.loads(r) if r else None} for h, p, n, s, a, b, r in rows]
