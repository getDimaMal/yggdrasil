"""
Representative Python code style for Yggdrasil.

Adapted from the project's models, planning, graph builder, storage and tests.
The examples illustrate the configuration in pyproject.toml and are not part
of production or the test suite.
"""

# A01 — imports: ordering, grouping, aliases and multiline wrapping.
# Based on auditor/models/requests.py and scripts/build_graph.py.
import hashlib
import json
import unittest
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TypedDict
from unittest.mock import MagicMock, call, patch
from urllib.parse import quote

# A02 — immutable models, annotations, decorator spacing and exact type checks.
# Adapted from auditor/models/experiment.py and auditor/models/requests.py.
MAX_BATCH_REQUESTS = 12
REQUEST_LIMIT = 1024
RESPONSE_LIMIT = 2048
MAX_RESULT_BYTES = 4096


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


@dataclass(frozen=True)
class ExecutionPolicy:
    """Reviewed experiment-specific limits; no universal defaults."""

    max_request_bytes: int
    max_response_bytes: int
    max_result_bytes: int
    reserved_tokens: int = 10000
    paid_budget: int = 0

    def __post_init__(self):
        require(
            all(
                type(value) is int and 0 < value <= ceiling
                for value, ceiling in (
                    (self.max_request_bytes, REQUEST_LIMIT),
                    (self.max_response_bytes, RESPONSE_LIMIT),
                    (self.max_result_bytes, MAX_RESULT_BYTES),
                )
            ),
            "profile_size_limits",
        )


class RequestIdentity(TypedDict):
    task_id: str
    validator_id: str
    provider: str
    request_sha256: str


@dataclass(frozen=True)
class PreparedRequest:
    task_id: str
    validator_id: str
    provider: str
    body: bytes = field(repr=False)
    scope: str = "synthetic"

    @property
    def identity(self) -> RequestIdentity:
        return {
            "task_id": self.task_id,
            "validator_id": self.validator_id,
            "provider": self.provider,
            "request_sha256": hashlib.sha256(self.body).hexdigest(),
        }


# A03 — short/long signatures, keyword-only args, default values, call layout.
# Adapted from auditor/services/planning.py and pipeline/src/validate_alignment.py.
def index_state(state, *, identity_check):
    return [identity_check(item) for item in state]


def build_plan(
    *,
    activation_id,
    approval_ref,
    revision,
    expires_at,
    prepared,
    reservations,
    provider_budgets,
    rights_ref,
    policy,
    paid_budget=0,
):
    """
    Build a manifest for offline review.

    Example (docstring formatting probe)::

        budgets = {"fixture-provider": {"requests": 2, "tokens": 20000}}
        result = sorted([3, 1, 2])

    The example contains no real request or activation metadata.
    """
    require(type(paid_budget) is int and paid_budget == 0, "paid_budget")
    require(0 < len(prepared) <= MAX_BATCH_REQUESTS, "batch_size")

    attempts = []
    totals = {}

    for p in prepared:
        require(0 < len(p.body) <= min(REQUEST_LIMIT, policy.max_request_bytes), "request_size")

        identity = p.identity
        token_bound = reservations[identity["request_sha256"]]

        attempts.append({"identity": identity, "reserved_tokens": token_bound})

        counter = totals.setdefault(p.provider, {"requests": 0, "tokens": 0})
        counter["requests"] += 1
        counter["tokens"] += token_bound

    require(
        set(reservations) == {a["identity"]["request_sha256"] for a in attempts}, "reservation_set"
    )

    for name, total in totals.items():
        cap = provider_budgets[name]

        require(
            isinstance(cap, dict)
            and set(cap) == {"requests", "tokens"}
            and all(n > 0 for n in cap.values()),
            "invalid_budget",
        )

        require(all(total[k] <= cap[k] for k in total), "provider_budget")

    return {
        "schema": "fixture-plan",
        "version": 1,
        "activation_id": activation_id,
        "approval_ref": approval_ref,
        "rights_ref": rights_ref,
        "revision": revision,
        "expires_at": expires_at,
        "paid_budget": 0,
        "provider_budgets": provider_budgets,
        "attempts": attempts,
    }


def sample_calls(prepared, policy):
    reservations = {p.identity["request_sha256"]: 10000 for p in prepared}

    return build_plan(
        activation_id="fixture",
        approval_ref="fixture",
        revision="a" * 64,
        expires_at="2099-01-01T00:00:00+00:00",
        prepared=prepared,
        reservations=reservations,
        provider_budgets={"fixture-provider": {"requests": 3, "tokens": 30000}},
        rights_ref="fixture",
        policy=policy,
    )


# A04 — compact and multiline collections and calls.
# Based on the COLUMNS tuple in scripts/build_graph.py.
COLUMNS = (
    "id",
    "parent_id",
    "name",
    "level",
    "type",
    "domain",
    "prerequisite_ids",
    "external_codes",
    "description",
)
REQUIRED_VALUES = ("id", "name", "type", "domain")
BUDGET = {"requests": 3, "tokens": 30000}


def compare_calls(consume):
    consume("fixture", 3, True)
    consume(
        "fixture",
        requests=3,
        tokens=30000,
        validator="fixture-validator",
        provider="fixture-provider",
        offline=True,
    )


# A05 — nested dicts, comprehensions, generators, slicing, ternary, f-strings.
# Adapted from scripts/build_graph.py and auditor/services/planning.py.
def split_list(value):
    return [part.strip() for part in value.split(";") if part.strip()]


def build_node(row, *, source_ids, edges):
    node_id = row["id"]

    node = {
        "id": node_id,
        "name": row["name"],
        "level": row["level"],
        "type": row["type"],
        "domain": row["domain"],
        "description": row["description"],
        "externalCodes": split_list(row["external_codes"]),
    }

    attributes = {key: value for key, value in row.items() if key not in COLUMNS}
    if attributes:
        node["attributes"] = attributes

    sources = {
        "contains": [row["parent_id"]] if row["parent_id"] else [],
        "prerequisite": split_list(row["prerequisite_ids"]),
    }

    for edge_type, ids in sources.items():
        for source_id in ids:
            edge_id = f"{edge_type}:{quote(source_id, safe='')}:{quote(node_id, safe='')}"
            edges.append({"id": edge_id, "source": source_id, "target": node_id})

    visible = source_ids[1 : len(source_ids) - 1 : 2]

    return node, visible, any(source_id == node_id for source_id in source_ids)


# A06 — SQL, byte literals, raw strings, f-strings and adjacent literals.
# Adapted from auditor/storage/ledger.py. No actual database is opened here.
SQL = """
CREATE TABLE attempts (
    request_hash TEXT PRIMARY KEY,
    identity TEXT NOT NULL,
    provider TEXT NOT NULL,
    reserved_tokens INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('pending', 'reserved', 'finished', 'unknown')
    ),
    reserved_at TEXT,
    finished_at TEXT,
    receipt TEXT
)
"""

SQL_SELECT = """
SELECT
    request_hash,
    identity,
    reserved_tokens
FROM attempts
WHERE
    provider = ?
    AND status = 'pending'
ORDER BY reserved_at
"""

FIXTURE_BYTES = b'{"scope":"synthetic","paid_budget":0}'
FIXTURE_REGEX = r"^[A-Za-z0-9_-]+$"
ESCAPED_QUOTE = 'The validator said "ready".'
APOSTROPHE = "The validator's result"
ADJACENT = (
    "An intentionally long fixture description "
    "illustrates adjacent string literals without changing their value."
)


@contextmanager
def transaction(db):
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def reserve(db, request_hash, now):
    db.execute(
        "UPDATE attempts SET status='reserved', reserved_at=? WHERE request_hash=?",
        (now.isoformat(), request_hash),
    )

    return db.execute(
        "SELECT identity, status FROM attempts WHERE request_hash=?", (request_hash,)
    ).fetchone()


# A07 — exception chaining, comments and blank lines; adapted from build_graph.py.
def parse_fixture(text, node_id):
    try:
        return json.loads(text)
    except (ValueError, TypeError) as error:
        # Preserve the original exception as evidence for debugging.
        raise ValueError(f"Invalid fixture for node {node_id!r}: {error}") from error


# A08 — unit-test structure, mocks and with/raises; adapted from test_planning.py.
class PlanningFixture(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.policy = ExecutionPolicy(1024, 2048, 4096)
        self.prepared = [
            PreparedRequest("fixture-task", "fixture-validator", "fixture-provider", FIXTURE_BYTES)
        ]

    def test_rejects_empty_plan(self):
        with self.assertRaisesRegex(ValueError, "batch_size"):
            sample_calls([], self.policy)

    def test_identity(self):
        result = self.prepared[0].identity

        self.assertEqual(result["request_sha256"], hashlib.sha256(FIXTURE_BYTES).hexdigest())

    def test_mock_transaction(self):
        db = MagicMock()

        with patch.object(db, "execute") as execute:
            reserve(db, "fixture-hash", self.now)

        execute.assert_has_calls(
            [
                call(
                    "UPDATE attempts SET status='reserved', reserved_at=? WHERE request_hash=?",
                    (self.now.isoformat(), "fixture-hash"),
                ),
                call(
                    "SELECT identity, status FROM attempts WHERE request_hash=?", ("fixture-hash",)
                ),
                call().fetchone(),
            ]
        )


# A09 — indentation and explicit multiline layout.
def indentation_probe(value):
    if value:
        return {"active": True, "value": value}
    return {"active": False, "value": None}


FORMAT_CONTROL = {"first": 1, "second": 2}


# A10 — line-width samples (roughly 88/100/120 boundaries).
def width_probe(profile, experiment, validator, repository, configuration):
    compact = profile.validate(experiment, validator, strict=True, offline=True)
    extended = profile.validate(
        experiment, validator, repository=repository, strict=True, offline=True
    )
    result = profile.validate(
        experiment,
        validator,
        repository=repository,
        configuration=configuration,
        strict=True,
        offline=True,
    )

    return compact, extended, result


# A11 — guard clauses and cohesive processing keep control flow flat.
def process_experiments(experiments, process):
    for experiment in experiments:
        if not experiment.is_active:
            continue

        process_tasks(experiment.tasks, process)


def process_tasks(tasks, process):
    for task in tasks:
        if not task.is_valid:
            continue

        for validator in task.validators:
            if not validator.is_ready:
                continue

            process(task, validator)
