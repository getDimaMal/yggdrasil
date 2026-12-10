"""Offline binding of the exact eight YGG-046 Groq academic requests.

A plan is only a candidate for owner review: this module grants no execution
permission, reads no credentials and never sends requests or writes journals.
"""
import json
from pathlib import Path

from review_adapters import (GROQ_PILOT, SOURCE_SHA, TASK_SHA, baseline, digest,
                             encode, frozen_tasks, prepare_review)
from review_ledger import HEX, make_plan, require

# Immutable research input, not a transient engineering report.
EVIDENCE = Path(__file__).resolve().parents[2] / "data/reviews/wa-va-math/pilots/groq-multi-agent-v1/manifest.json"
EVIDENCE_BLOB = "84aff04317c6644adde32292d3fa9d4b6bc63b9bb53ab0e001867089c6eb5cb5"
VALIDATORS = ("groq_qwen", "groq_oss20")
MINUTE_TOKENS = 8000
DAILY_TOKENS = 200000
RESERVED_TOKENS = 43362

def load_frozen_preparation():
    raw = EVIDENCE.read_bytes()
    require(digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            == EVIDENCE_BLOB, "academic_evidence_digest")
    report = json.loads(raw)
    require(report["schema"] == "yggdrasil-groq-academic-preparation-v1"
            and report["cohort"] == "groq_only"
            and report["source_sha256"] == SOURCE_SHA
            and report["mode"] == "source_reconstruction_only"
            and report["verified_descriptors"] == 35
            and report["historical_matches"] == 4
            and report["provider_calls"] == report["canonical_changes"] == report["paid_budget"] == 0
            and report["execution_authorized"] is False
            and report["allocated_requests"] == 8
            and report["allocated_tokens"] == RESERVED_TOKENS
            and report["local_minute_tokens"] == MINUTE_TOKENS
            and report["local_daily_tokens"] == DAILY_TOKENS, "academic_evidence_scope")
    ids = [t["task_id"] for t in frozen_tasks()]
    require([t["task_id"] for t in report["tasks"]] == ids
            and all(t["historical_request_matches"] is True for t in report["tasks"]),
            "academic_task_set")
    rows = report["new_requests"]
    require([(r["task_id"], r["validator"]) for r in rows] ==
            [(tid, v) for tid in ids for v in VALIDATORS], "academic_request_set")
    require(len({r["request_sha256"] for r in rows}) == 8
            and sum(r["reserved_tokens"] for r in rows) == RESERVED_TOKENS,
            "academic_reservation")
    for task in report["tasks"]:
        require([r["validator"] for r in task["requests"]] == list(GROQ_PILOT),
                "academic_task_cohort")
        for r in task["requests"][1:]:
            expected = dict(r, task_id=task["task_id"],
                payload_sha256=task["payload_sha256"], reserved_tokens=r["reservation_floor"]+256)
            require(expected in rows and HEX.fullmatch(r["request_sha256"])
                    and r["reservation_floor"] == r["request_bytes"]+GROQ_PILOT[r["validator"]].max_output
                    and expected["reserved_tokens"] <= MINUTE_TOKENS, "academic_reservation")
    return report

def verify_reconstruction(report):
    """Check the live source reconstruction metadata against pinned evidence."""
    frozen = load_frozen_preparation()
    require(all(encode(report.get(k)) == encode(frozen[k]) for k in (
        "mode", "cohort", "source_sha256", "verified_descriptors",
        "historical_matches", "tasks", "new_requests", "allocated_requests",
        "allocated_tokens", "local_minute_tokens", "local_daily_tokens",
        "paid_budget", "provider_calls", "canonical_changes", "execution_authorized")),
        "academic_reconstruction_mismatch")
    return frozen

def candidate_plan(prepared, *, activation_id, approval_ref, revision, expires_at, rights_ref):
    """Bind only exact frozen requests, not a live claim or authorization."""
    report = load_frozen_preparation()
    prepared = tuple(prepared)
    require(len(prepared) == 8, "academic_request_set")
    expected = {(r["task_id"],r["validator"]):r for r in report["new_requests"]}
    reservations = {}
    for p in prepared:
        r = expected.pop((p.task_id, p.provider.validator_id), None)
        require(r is not None and p.scope == "frozen_wa_va"
                and p.source_sha256 == SOURCE_SHA and p.tasks_sha256 == TASK_SHA
                and p.provider == GROQ_PILOT[r["validator"]]
                and p.protocol_sha256 == baseline()[1]
                and p.payload_sha256 == r["payload_sha256"]
                and p.identity["request_sha256"] == r["request_sha256"]
                and len(p.body) == r["request_bytes"], "academic_request_binding")
        # Rebuild from the pinned descriptions; the body alone is not authority.
        payload = json.loads(json.loads(p.body)["messages"][1]["content"])
        descriptions = {}
        for side in ("washington", "virginia"):
            ctx = payload[side]
            for node in [ctx["requirement"]] + [n for level in ctx["ancestors_by_distance"] for n in level]:
                require(node["id"] not in descriptions or descriptions[node["id"]] == node["description"],
                        "academic_description_conflict")
                descriptions[node["id"]] = node["description"]
        require(p == prepare_review(r["validator"], p.task_id, descriptions),
                "academic_request_binding")
        reservations[r["request_sha256"]] = r["reserved_tokens"]
    require(not expected, "academic_request_set")
    return make_plan(activation_id=activation_id, approval_ref=approval_ref,
        revision=revision, expires_at=expires_at, prepared=prepared,
        reservations=reservations, provider_budgets={"groq":{"requests":8,"tokens":RESERVED_TOKENS}},
        rights_ref=rights_ref, paid_budget=0)
