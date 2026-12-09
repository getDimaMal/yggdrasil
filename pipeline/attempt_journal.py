"""Durable attempt journal for a single shared filesystem.

No provider access here. Call reserve() and durably persist its record BEFORE
sending a request. Unknown outcomes are held for manual reconciliation.
SQLite provides atomic transactions and cross-process exclusion on one host;
a GitHub-hosted runner's local DB alone is not durable across workflow runs.
"""
import hashlib
import json
import sqlite3
from datetime import datetime, timezone, timedelta

PROTOCOL = "attempt-journal-v1"

def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,
                      allow_nan=False)

def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()

def timestamp(now):
    if now.tzinfo is None:
        raise ValueError("timezone_required")
    return now.astimezone(timezone.utc).isoformat(timespec="microseconds")

class QueueError(RuntimeError):
    pass

class Journal:
    def __init__(self,path):
        self.db=sqlite3.connect(path,timeout=10,isolation_level=None)
        self.db.row_factory=sqlite3.Row
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS attempts(
          attempt_id TEXT PRIMARY KEY, task_id TEXT NOT NULL,
          identity TEXT NOT NULL, request_sha256 TEXT NOT NULL,
          provider TEXT NOT NULL, state TEXT NOT NULL,
          reserved_at TEXT NOT NULL, token_reservation INTEGER NOT NULL,
          finished_at TEXT, result TEXT, actual_tokens INTEGER, error_code TEXT
        );
        CREATE INDEX IF NOT EXISTS attempts_quota ON attempts(provider,reserved_at);
        """)

    def close(self):
        self.db.close()

    def reserve(self, *, task_id, source_sha256, protocol, provider, model,
                request_sha256, token_reservation, now, max_daily_calls=100,
                max_daily_tokens=100000, max_minute_calls=4,
                max_minute_tokens=6000):
        # Identity includes the exact prepared request, so changed prompts
        # produce distinct attempts rather than silently replacing a result.
        if not all(isinstance(x,str) and x for x in (
                task_id,source_sha256,protocol,provider,model,request_sha256)):
            raise ValueError("invalid_identity")
        if type(token_reservation) is not int or token_reservation <= 0:
            raise ValueError("invalid_token_reservation")
        ident=dict(task_id=task_id,source_sha256=source_sha256,protocol=protocol,
                   provider=provider,model=model,request_sha256=request_sha256)
        attempt=digest(ident)
        stamp=timestamp(now)
        day=timestamp(now.astimezone(timezone.utc).replace(hour=0,minute=0,
                                                           second=0,microsecond=0))
        minute=timestamp(now-timedelta(seconds=60))
        self.db.execute("BEGIN IMMEDIATE")
        try:
            prior=self.db.execute("SELECT state FROM attempts WHERE attempt_id=?",
                                  (attempt,)).fetchone()
            if prior:
                raise QueueError("already_recorded_"+prior["state"])
            # A previous ambiguous outcome on this logical task blocks even a
            # new request configuration until a human reconciles the record.
            if self.db.execute("""SELECT 1 FROM attempts WHERE task_id=?
                 AND provider=? AND state IN ('leased','unknown_outcome')""",
                 (task_id,provider)).fetchone():
                raise QueueError("unresolved_previous_attempt")
            for since,calls,tokens in ((day,max_daily_calls,max_daily_tokens),
                                      (minute,max_minute_calls,max_minute_tokens)):
                used=self.db.execute("""SELECT count(*) AS n,
                  coalesce(sum(max(token_reservation,coalesce(actual_tokens,0))),0) AS t
                  FROM attempts WHERE provider=? AND reserved_at>=?""",
                  (provider,since)).fetchone()
                if used["n"]+1>calls or used["t"]+token_reservation>tokens:
                    raise QueueError("quota_pause")
            self.db.execute("""INSERT INTO attempts
                (attempt_id,task_id,identity,request_sha256,provider,state,
                 reserved_at,token_reservation) VALUES(?,?,?,?,?,'leased',?,?)""",
                (attempt,task_id,canonical(ident),request_sha256,provider,stamp,
                 token_reservation))
            self.db.execute("COMMIT")
            return attempt
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def finish(self,attempt,*,state,now,result=None,actual_tokens=None,error_code=None):
        if state not in ("provisional","unknown_outcome","failed_terminal","quota_pause"):
            raise ValueError("invalid_transition")
        if state=="provisional":
            if not isinstance(result,dict) or type(actual_tokens) is not int or actual_tokens<0:
                raise ValueError("validated_result_and_usage_required")
        elif result is not None or not error_code:
            raise ValueError("failure_requires_code_without_result")
        if actual_tokens is not None and (type(actual_tokens) is not int or actual_tokens<0):
            raise ValueError("invalid_usage")
        stamp=timestamp(now)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            updated=self.db.execute("""UPDATE attempts SET state=?,finished_at=?,
                 result=?,actual_tokens=?,error_code=? WHERE attempt_id=?
                 AND state='leased' AND reserved_at<=?""",
                 (state,stamp,canonical(result) if result is not None else None,
                  actual_tokens,error_code,attempt,stamp))
            if updated.rowcount!=1:
                raise QueueError("not_leased_or_already_finished")
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def snapshot(self):
        records=[]
        for row in self.db.execute("SELECT * FROM attempts ORDER BY attempt_id"):
            d=dict(row)
            d["identity"]=json.loads(d["identity"])
            if d["result"] is not None:
                d["result"]=json.loads(d["result"])
            records.append(d)
        return {"protocol":PROTOCOL,"attempts":records}
