"""
Owner approval, runtime context and durable claim validation.

Metadata checks are not independent attestation or execution authority.
"""

import json
from datetime import datetime, timezone

from ..auditor_utils import HEX, ID, digest, encode, require, utc
from ..models.infrastructure_model import (
    ExecutionContext,
    ExecutionTrust,
    JournalConfiguration,
    WorkflowIdentity,
)
from .experiment_manifest_service import ExperimentManifestService

EVENT_FIELDS = {
    "repository",
    "ref",
    "actor",
    "event_name",
    "run_attempt",
    "before",
    "after",
    "message",
    "run_id",
}

OWNER_APPROVAL_SCHEMA = "owner-approval"
OWNER_APPROVAL_VERSION = 2
OWNER_APPROVAL_FIELDS = {
    "schema",
    "version",
    "profile_blob",
    "activation_id",
    "revision",
    "approved_at",
    "expires_at",
    "owner",
    "rights_ref",
    "account_ref",
    "environment_ref",
    "paid_budget",
    "requests",
    "reserved_tokens",
    "minute_tokens",
    "daily_tokens_available",
    "daily_requests_available",
    "exclusive_account_window",
    "public_subset_only",
    "publish_normalized_results",
}


def _validate_owner_approval_schema(record, *, expected_profile_blob):
    """Validate the single profile-bound metadata contract, not execution authority."""
    require(
        isinstance(expected_profile_blob, str) and HEX.fullmatch(expected_profile_blob),
        "owner_approval_profile",
    )
    require(
        isinstance(record, dict)
        and set(record) == OWNER_APPROVAL_FIELDS
        and record.get("schema") == OWNER_APPROVAL_SCHEMA
        and type(record.get("version")) is int
        and record["version"] == OWNER_APPROVAL_VERSION,
        "owner_approval",
    )
    require(record["profile_blob"] == expected_profile_blob, "owner_approval_profile")
    return record


MAX_CONFIG_BYTES = 32_768


def build_activation_message(plan, reservation_commit):
    return (
        "Authorize auditor batch "
        + plan["activation_id"]
        + " "
        + digest(encode(plan))
        + " "
        + reservation_commit
    )


def require_reviewed_profile(experiment, deployment):
    """Match externally supplied anchors, never infer authority from a manifest."""
    require(type(deployment) is ExecutionTrust, "deployment_trust")
    require(experiment.profile.profile_blob == deployment.profile_blob, "execution_profile_pin")
    ExperimentManifestService.verify_profile(experiment.profile, deployment.profile_blob)
    require(
        {v.provider.credential_ref for v in experiment.profile.validators}
        == {deployment.credential_ref},
        "execution_credential_binding",
    )


def require_profile_storage(configuration, experiment):
    """The independently reviewed current journal belongs to exactly one profile."""
    require(type(configuration) is JournalConfiguration, "store_configuration")
    expected = experiment.profile.profile_blob
    require(configuration.profile_blob == expected, "execution_storage_profile")
    if configuration.experiment_directory is not None:
        require(
            configuration.experiment_directory.rsplit("/", 1)[-1]
            == experiment.profile.experiment_id,
            "execution_storage_experiment",
        )


def require_execution_context(context, store):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require(store.configuration == context.journal, "execution_storage_binding")
    return context


class ExperimentAuthorizationService:
    def __init__(self, planning, *, validate_observation, verify_runner_context):
        self._planning = planning
        self._validate_observation = validate_observation
        self._verify_runner_context = verify_runner_context

    def validate_reservation_binding(
        self,
        plan,
        journal_snapshot,
        reservation_commit,
        activation_sha,
        event,
        *,
        identity,
        now=None,
    ):
        """
        Validate metadata binding only; never an execution authorization.

        Inputs representing the event and snapshot must originate from trusted
        runtime/controller readers in production, not editable workflow inputs.
        """
        require(type(identity) is WorkflowIdentity, "execution_identity_missing")
        require(isinstance(event, dict) and set(event) == EVENT_FIELDS, "gate_event")
        require(
            all(
                isinstance(s, str) and HEX.fullmatch(s)
                for s in (reservation_commit, activation_sha, plan["revision"])
            ),
            "gate_sha",
        )
        require(
            isinstance(event["run_id"], str)
            and event["run_id"].isascii()
            and event["run_id"].isdigit()
            and 0 < len(event["run_id"]) <= 24
            and event["run_id"][0] != "0",
            "gate_run_id",
        )
        require(
            event["repository"] == identity.repository
            and event["ref"] == identity.ref
            and event["actor"] == identity.actor
            and event["event_name"] == "push"
            and type(event["run_attempt"]) is int
            and event["run_attempt"] == 1,
            "gate_event",
        )
        require(
            event["before"] == reservation_commit
            and event["after"] == activation_sha
            and len({plan["revision"], reservation_commit, activation_sha}) == 3,
            "gate_revision",
        )
        require(
            event["message"] == build_activation_message(plan, reservation_commit), "gate_message"
        )
        head, state = journal_snapshot
        require(head == reservation_commit, "gate_journal_head")
        self._planning.index_state(state)
        require(bool(state["batches"]), "gate_unreserved")
        b = state["batches"][-1]
        require("claim" not in b and "closure" not in b, "claim_already_consumed")
        require(
            b["plan_sha256"] == digest(encode(plan))
            and b["activation_id"] == plan["activation_id"]
            and b["revision"] == plan["revision"]
            and b["expires_at"] == plan["expires_at"]
            and encode(b["attempts"]) == encode(plan["attempts"]),
            "gate_reservation_binding",
        )
        now = datetime.now(timezone.utc) if now is None else utc(now)
        require(utc(b["reserved_at"]) <= now < utc(plan["expires_at"]), "gate_expiry")
        return {
            "run_id": event["run_id"],
            "activation_sha": activation_sha,
            "reservation_commit": reservation_commit,
            "plan_sha256": digest(encode(plan)),
        }

    def validate_approval(self, record, *, identity, now=None):
        """Validate a reviewed approval record; no storage or execution authority."""
        profile = self._planning.experiment.profile
        policy = profile.policy
        require(type(identity) is WorkflowIdentity, "execution_identity_missing")
        _validate_owner_approval_schema(record, expected_profile_blob=profile.profile_blob)
        require(record["owner"] == identity.actor, "owner_approval")
        require(
            all(
                isinstance(record[k], str)
                and ID.fullmatch(record[k])
                and not any(
                    x in record[k].lower()
                    for x in ("fixture", "not-authorized", "rehearsal", "offline")
                )
                for k in ("activation_id", "rights_ref", "account_ref", "environment_ref")
            ),
            "owner_approval_reference",
        )
        require(
            isinstance(record["revision"], str) and HEX.fullmatch(record["revision"]),
            "owner_approval_revision",
        )
        current = datetime.now(timezone.utc) if now is None else utc(now)
        approved, expiry = utc(record["approved_at"]), utc(record["expires_at"])
        require(
            approved <= current < expiry
            and 0 < (expiry - approved).total_seconds() <= policy.max_approval_seconds,
            "owner_approval_window",
        )
        daily_requests = record["daily_requests_available"]
        require(
            all(
                type(record[k]) is int
                for k in (
                    "paid_budget",
                    "requests",
                    "reserved_tokens",
                    "minute_tokens",
                    "daily_tokens_available",
                    "daily_requests_available",
                )
            )
            and record["paid_budget"] == policy.paid_budget
            and record["requests"] == policy.max_requests
            and record["reserved_tokens"] == policy.reserved_tokens
            and record["minute_tokens"] == policy.minute_tokens
            and policy.reserved_tokens <= record["daily_tokens_available"] <= policy.daily_tokens
            and policy.max_requests <= daily_requests <= policy.max_daily_requests
            and record["exclusive_account_window"] is True
            and record["public_subset_only"] is True
            and record["publish_normalized_results"] is True,
            "owner_approval_budget",
        )
        return record

    def build_plan_from_approval(self, record, *, identity, now=None):
        policy = self._planning.experiment.profile.policy
        self.validate_approval(record, identity=identity, now=now)
        _, attempts = self._planning.experiment.build_receipt_contexts()
        # Bind the complete validated current record, including its schema/version.
        return {
            "schema": self._planning.plan_schema,
            "version": self._planning.plan_version,
            "activation_id": record["activation_id"],
            "approval_ref": "owner-approval-" + digest(encode(record)),
            "rights_ref": record["rights_ref"],
            "revision": record["revision"],
            "expires_at": utc(record["expires_at"]).isoformat(),
            "paid_budget": policy.paid_budget,
            "scope": self._planning.experiment.profile.scope,
            "provider_budgets": {
                policy.provider_id: {
                    "requests": policy.max_requests,
                    "tokens": policy.reserved_tokens,
                }
            },
            "attempts": attempts,
        }

    def build_activation(self, record, reservation_commit, *, identity, now=None):
        require(
            isinstance(reservation_commit, str) and HEX.fullmatch(reservation_commit),
            "academic_reservation_head",
        )
        return encode(
            {
                "approval": record,
                "plan": self.build_plan_from_approval(record, identity=identity, now=now),
                "reservation_commit": reservation_commit,
            }
        )

    def validate_activation_record(self, config, reservation_commit, batch, *, identity):
        """Check durable activation bytes against the exact reserved plan at reservation time."""
        require(
            isinstance(config, bytes) and 0 < len(config) <= MAX_CONFIG_BYTES,
            "academic_activation_config",
        )
        try:
            obj = json.loads(config)
        except (ValueError, UnicodeError):
            require(False, "academic_activation_config")
        require(
            isinstance(obj, dict) and set(obj) == {"approval", "plan", "reservation_commit"},
            "academic_activation_config",
        )
        plan = self.build_plan_from_approval(
            obj["approval"], identity=identity, now=batch["reserved_at"]
        )
        require(
            isinstance(reservation_commit, str) and HEX.fullmatch(reservation_commit),
            "academic_reservation_head",
        )
        require(
            config
            == encode(
                {
                    "approval": obj["approval"],
                    "plan": plan,
                    "reservation_commit": reservation_commit,
                }
            ),
            "academic_activation_config",
        )
        require(
            digest(encode(plan)) == batch["plan_sha256"]
            and plan["revision"] == batch["revision"]
            and plan["activation_id"] == batch["activation_id"]
            and plan["expires_at"] == batch["expires_at"]
            and encode(plan["attempts"]) == encode(batch["attempts"]),
            "gate_reservation_binding",
        )
        return build_activation_message(plan, reservation_commit)

    def verify_activation(
        self,
        *,
        plan,
        snapshot,
        config,
        env,
        raw_event,
        head,
        parents,
        message,
        changes,
        identity,
        deployment,
        approval,
        now=None,
    ):
        """
        Validate immutable activation metadata, not an attestation or grant.

        Activation adds only canonical metadata to the exact reserved parent.
        It cannot change Python, workflow or source inputs.
        Raw Git facts must come from the checked-out object, not user input.
        """
        require_reviewed_profile(self._planning.experiment, deployment)
        reservation = snapshot[0]
        require(
            encode(plan)
            == encode(self.build_plan_from_approval(approval, identity=identity, now=now)),
            "owner_approval_plan",
        )
        require(
            isinstance(reservation, str) and HEX.fullmatch(reservation), "academic_reservation_head"
        )
        expected_config = encode(
            {"approval": approval, "plan": plan, "reservation_commit": reservation}
        )
        require(
            isinstance(config, bytes)
            and len(config) <= MAX_CONFIG_BYTES
            and config == expected_config,
            "academic_activation_config",
        )
        expected_changes = ["A\t" + identity.activation_path]
        require(
            changes == expected_changes and env.get("GITHUB_JOB") == identity.job_key,
            "academic_activation_tree",
        )
        context = self._verify_runner_context(
            env,
            raw_event,
            head=head,
            parents=parents,
            message=message,
            expected_message=build_activation_message(plan, reservation),
            identity=identity,
            deployment=deployment,
        )
        event = dict(
            repository=env["GITHUB_REPOSITORY"],
            ref=env["GITHUB_REF"],
            actor=env["GITHUB_ACTOR"],
            event_name="push",
            run_attempt=1,
            before=raw_event["before"],
            after=raw_event["after"],
            message=message,
            run_id=context["run_id"],
        )
        return self.validate_reservation_binding(
            plan, snapshot, reservation, head, event, identity=identity, now=now
        )

    def verify_claim_readback(
        self, *, before, after, binding, nonce, now=None, observed_required=False, identity=None
    ):
        """Validate the exact claim transition and binding, not authorize inference."""
        old_head, previous = before
        head, state = after
        require(
            old_head == binding["reservation_commit"]
            and head != old_head
            and isinstance(head, str)
            and HEX.fullmatch(head),
            "academic_claim_head",
        )
        require(
            self._planning.verify_transition(previous, state, previous_commit=old_head)
            == digest(encode(state)),
            "academic_claim_transition",
        )
        require(len(previous["batches"]) == len(state["batches"]), "academic_claim_transition")
        batch = state["batches"][-1]
        require(
            "claim" in batch and "result" not in batch and "closure" not in batch,
            "academic_claim_missing",
        )
        claim = batch["claim"]
        require(
            batch["plan_sha256"] == binding["plan_sha256"]
            and claim["run_id"] == binding["run_id"]
            and claim["activation_sha"] == binding["activation_sha"]
            and claim["reservation_commit"] == old_head
            and claim["nonce"] == nonce,
            "academic_claim_binding",
        )
        if observed_required or "observation" in claim:
            self._validate_observation(
                claim.get("observation"),
                run_id=binding["run_id"],
                activation_sha=binding["activation_sha"],
                phase="claim",
                identity=identity,
            )
        current = datetime.now(timezone.utc) if now is None else utc(now)
        require(
            utc(claim["claimed_at"]) <= current < utc(batch["expires_at"]), "academic_claim_expired"
        )
        return {
            **binding,
            "claim_commit": head,
            "state_sha256": digest(encode(state)),
            "execution_authorized": False,
        }
