"""Execution result validation and publication."""

import json
from datetime import datetime, timezone

from auditor.auditor_utils import HEX, digest, encode, require, utc
from auditor.models.receipts import MAX_RESULT_BYTES, validate_receipt, validate_result_schema
from auditor.models.wire import receipt_usage_counts

from .github_adapter import decode_receipt_lines, encode_receipt_lines


def _validate_bundle(bundle, batch, claim_commit, *, experiment, academic_prepared, live=False):
    policy = experiment.profile.policy
    validate_result_schema(bundle)
    require(len(encode(bundle)) <= policy.max_result_bytes, "result_size")
    require(
        set(academic_prepared) == {a["identity"]["request_sha256"] for a in batch["attempts"]},
        "result_coverage",
    )
    return validate_receipt(
        bundle,
        batch,
        claim_commit,
        mode="live" if live else "rehearsal",
        scope=experiment.profile.scope,
        prepared_for=lambda identity: academic_prepared[identity["request_sha256"]],
        validate_decision=experiment.validate_live_decision
        if live
        else experiment.validate_decision,
        usage_counts=receipt_usage_counts,
        expected_count=policy.max_requests,
        ordered=True,
        allow_initial_not_run=True,
        strict_expiry=live,
        min_spacing=policy.spacing_seconds if live else 0,
    )


def validate_rehearsal_bundle(bundle, batch, claim_commit, *, experiment):
    views, expected = experiment.receipt_contexts()
    require(batch["attempts"] == expected, "academic_result_frozen_set")
    return _validate_bundle(
        bundle, batch, claim_commit, academic_prepared=views, experiment=experiment
    )


def validate_runner_bundle(bundle, batch, claim_commit, *, experiment):
    views, expected = experiment.receipt_contexts()
    require(batch["attempts"] == expected, "academic_result_frozen_set")
    return _validate_bundle(
        bundle, batch, claim_commit, academic_prepared=views, live=True, experiment=experiment
    )


def encode_runner_receipt(bundle, batch, claim_commit, *, experiment):
    validate_runner_bundle(bundle, batch, claim_commit, experiment=experiment)
    return encode_receipt_lines(bundle)


class ExecutionPublicationService:
    """Verify observed receipts and assemble reviewed journal result transitions."""

    def __init__(self, verify_observation_continuity):
        self._verify_observation_continuity = verify_observation_continuity

    def attach_observed_receipt(
        self, logs, *, batch, claim_commit, observation, identity, experiment
    ):
        """Attach the verified job metadata to logs fetched by the trusted controller."""
        self._verify_observation_continuity(batch["claim"], observation, identity=identity)
        runner, sha = decode_receipt_lines(logs)
        validate_runner_bundle(runner, batch, claim_commit, experiment=experiment)
        bundle = {**runner, "origin": {**observation, "receipt_sha256": sha}}
        require(len(encode(bundle)) <= experiment.profile.policy.max_result_bytes, "result_size")
        return bundle

    def validate_live_bundle(self, bundle, batch, claim_commit, *, experiment, identity):
        require(isinstance(bundle, dict) and "origin" in bundle, "live_result_origin")
        o = bundle["origin"]
        runner = {k: v for k, v in bundle.items() if k != "origin"}
        require(
            isinstance(o, dict) and o.get("receipt_sha256") == digest(encode(runner)),
            "live_result_origin",
        )
        require("observation" in batch["claim"], "controller_observation")
        self._verify_observation_continuity(
            batch["claim"], {k: v for k, v in o.items() if k != "receipt_sha256"}, identity=identity
        )
        require(
            len(encode(bundle))
            <= min(MAX_RESULT_BYTES, experiment.profile.policy.max_result_bytes),
            "result_size",
        )
        return validate_runner_bundle(runner, batch, claim_commit, experiment=experiment)

    def build_publication(
        self, previous, head, bundle, *, identity, experiment, planning, now=None
    ):
        require(
            bool(previous["batches"]) and isinstance(head, str) and HEX.fullmatch(head),
            "result_claim",
        )
        batch = previous["batches"][-1]
        require(
            "claim" in batch and "result" not in batch and "closure" not in batch,
            "result_already_finalized",
        )
        require("observation" in batch["claim"], "controller_observation")
        totals = self.validate_live_bundle(
            bundle, batch, head, identity=identity, experiment=experiment
        )
        current = datetime.now(timezone.utc) if now is None else utc(now)
        require(
            current >= utc(batch["claim"]["claimed_at"])
            and all(
                row["finished_at"] is None or utc(row["finished_at"]) <= current
                for row in bundle["ledger"]
            ),
            "result_time",
        )
        pointer = {
            "claim_commit": head,
            "bundle_sha256": digest(encode(bundle)),
            "recorded_at": current.isoformat(),
            "totals": totals,
        }
        candidate = json.loads(encode(previous))
        candidate["batches"][-1]["result"] = pointer
        planning.verify_transition(previous, candidate, previous_commit=head)
        return candidate, pointer
