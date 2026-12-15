"""Experiment preparation, request binding and source reconstruction."""

import json
from dataclasses import dataclass
from types import MappingProxyType

from ..auditor_utils import HEX, ValidationError, digest, encode, git_blob_digest, positive, require
from ..models.experiment_model import (
    MAX_BATCH_REQUESTS,
    MIN_REQUEST_SPACING_SECONDS,
    PREPARATION_SCHEMA,
    PREPARATION_VERSION,
    ExperimentProfile,
)
from ..models.infrastructure_model import MAX_ATTEMPT_SECONDS
from ..models.receipt_model import ReceiptContext
from ..models.request_model import PreparedRequest
from ..models.wire_protocol import build_request
from ..models.wire_protocol import normalize as normalize_response


@dataclass(frozen=True)
class ExperimentService:
    profile: ExperimentProfile
    method: object

    def __post_init__(self):
        require(type(self.profile) is ExperimentProfile, "experiment_profile")
        profile = self.profile
        # The composition loader independently verifies these anchors. Also
        # reject inconsistent immutable views passed across service boundaries.
        require(digest(profile.tasks_bytes) == profile.tasks_sha256, "profile_task_digest")
        pins = [
            (profile.protocol_bytes, profile.protocol_blob),
            (profile.preparation_bytes, profile.preparation_blob),
        ]
        require(
            isinstance(profile.profile_blob, str) and HEX.fullmatch(profile.profile_blob),
            "profile_digest",
        )
        for raw, pin in pins:
            require(git_blob_digest(raw) == pin, "profile_evidence_digest")
        selected = self.get_tasks()
        all_tasks = {t["task_id"]: t for t in json.loads(profile.tasks_bytes)}
        require(
            bool(selected)
            and len({t["task_id"] for t in selected}) == len(selected)
            and all(all_tasks.get(t["task_id"]) == t for t in selected),
            "profile_task_selection",
        )
        require(
            all(
                n["source_version"] == profile.source_version
                for n in self.method.collect_descriptors(selected)[0].values()
            ),
            "profile_source_version",
        )
        require(
            profile.policy.paid_budget == 0
            and 0 < profile.policy.reserved_tokens <= profile.policy.daily_tokens
            and 0 < profile.policy.spacing_seconds < profile.policy.max_batch_seconds,
            "profile_resource_policy",
        )
        validators = self.get_validators()
        require(
            len(validators) == len(self.profile.validators)
            and all(v.protocol_id == self.profile.protocol_id for v in validators.values()),
            "profile_validator_binding",
        )
        self.method.validate_protocol(self.get_protocol()[0])
        self.validate_plan()

    def get_validators(self):
        return MappingProxyType({v.id: v for v in self.profile.validators})

    def get_protocol(self):
        return json.loads(self.profile.protocol_bytes), digest(self.profile.protocol_bytes)

    def get_tasks(self):
        return json.loads(self.profile.selected_tasks_bytes)

    def prepare_synthetic(self, validator_id):
        task_id, payload, primary, evidence = self.method.build_synthetic_payload()
        return self.prepare(validator_id, task_id, payload, primary, evidence, "synthetic")

    def get_decision_schema(self):
        return self.get_protocol()[0]["response_format"]["json_schema"]["schema"]

    def validate_decision(self, prepared, decision):
        return self.method.validate_decision(prepared, decision, schema=self.get_decision_schema())

    def validate_live_decision(self, prepared, decision):
        self.validate_decision(prepared, decision)
        require("OFFLINE FIXTURE ONLY" not in decision["rationale"], "result_fixture_marker")

    def normalize(self, prepared, raw):
        require(
            isinstance(raw, bytes) and len(raw) <= self.profile.policy.max_response_bytes,
            "response_size",
        )
        return normalize_response(prepared, raw, validate_decision=self.validate_decision)

    def compare(self, prepared, records):
        return self.method.compare(
            prepared,
            records,
            expected_validators=self.get_validators(),
            schema=self.get_decision_schema(),
            protocol_id=self.profile.protocol_id,
        )

    def prepare(self, validator_id, task_id, payload, primary, evidence, scope):
        validators = self.get_validators()
        if validator_id not in validators or scope not in ("synthetic", self.profile.scope):
            raise ValidationError("unsupported_configuration")
        validator = validators[validator_id]
        proto, protocol_sha = self.get_protocol()
        raw = build_request(
            validator,
            proto["system_instructions"],
            proto["response_format"],
            payload,
            strict_privacy=scope == self.profile.scope,
        )
        require(len(raw) <= self.profile.policy.max_request_bytes, "request_size_limit")
        return PreparedRequest(
            validator,
            task_id,
            scope,
            self.profile.source_sha256 if scope == self.profile.scope else "",
            self.profile.tasks_sha256 if scope == self.profile.scope else "",
            protocol_sha,
            digest(encode(payload)),
            primary,
            evidence,
            raw,
        )

    def prepare_review(self, validator_id, task_id, descriptions, *, public_training=False):
        """Prepare a pinned research request offline; public-training routing is disabled."""
        if type(public_training) is not bool:
            raise ValidationError("public_training_policy")
        task = next((t for t in self.get_tasks() if t["task_id"] == task_id), None)
        if task is None:
            raise ValidationError("task_outside_experiment")
        if public_training:
            raise ValidationError("public_training_provider")
        payload, primary, evidence = self.method.render_payload(task, descriptions)
        return self.prepare(validator_id, task_id, payload, primary, evidence, self.profile.scope)

    def validate_plan(self):
        """Check exact request coverage and conservative bounds without outcomes."""
        profile = self.profile
        policy = profile.policy
        report = json.loads(profile.preparation_bytes)
        ids = [t["task_id"] for t in self.get_tasks()]
        validators = self.get_validators()
        require(
            isinstance(report, dict)
            and set(report)
            == {
                "schema",
                "version",
                "mode",
                "experiment_id",
                "source_sha256",
                "task_ids",
                "descriptor_count",
                "requests",
                "provider_calls",
                "canonical_changes",
                "execution_authorized",
            }
            and report["schema"] == PREPARATION_SCHEMA
            and type(report["version"]) is int
            and report["version"] == PREPARATION_VERSION
            and report["mode"] == "prepared_plan"
            and report["experiment_id"] == profile.experiment_id
            and report["source_sha256"] == profile.source_sha256
            and report["task_ids"] == ids
            and type(report["descriptor_count"]) is int
            and report["descriptor_count"]
            == len(self.method.collect_descriptors(self.get_tasks())[0])
            and type(report["provider_calls"]) is int
            and report["provider_calls"] == 0
            and type(report["canonical_changes"]) is int
            and report["canonical_changes"] == 0
            and report["execution_authorized"] is False,
            "experiment_preparation",
        )
        require(
            profile.scope != "synthetic"
            and all(v.provider.id == policy.provider_id for v in validators.values())
            and all(
                positive(getattr(policy, k))
                for k in (
                    "reserved_tokens",
                    "minute_tokens",
                    "daily_tokens",
                    "spacing_seconds",
                    "max_batch_seconds",
                    "max_requests",
                    "reservation_margin",
                    "max_daily_requests",
                    "max_approval_seconds",
                )
            )
            and type(policy.paid_budget) is int
            and policy.paid_budget == 0
            and 0 < policy.max_requests <= min(MAX_BATCH_REQUESTS, policy.max_daily_requests)
            and policy.spacing_seconds >= MIN_REQUEST_SPACING_SECONDS
            and policy.max_batch_seconds
            >= (
                policy.max_requests * MAX_ATTEMPT_SECONDS
                + (policy.max_requests - 1) * policy.spacing_seconds
            )
            and policy.max_batch_seconds < policy.max_approval_seconds
            and policy.reserved_tokens <= policy.daily_tokens,
            "experiment_resource_policy",
        )
        # The profile's ordered validator cohort is the sole source of order.
        # The exact task/validator product below independently checks every row.
        selected = list(validators)
        require(bool(selected), "profile_validator_binding")
        rows = report["requests"]
        require(
            isinstance(rows, list)
            and all(
                isinstance(r, dict)
                and set(r)
                == {
                    "validator",
                    "request_bytes",
                    "request_sha256",
                    "reservation_floor",
                    "task_id",
                    "payload_sha256",
                    "reserved_tokens",
                }
                for r in rows
            ),
            "academic_request_set",
        )
        require(
            len(rows) == policy.max_requests
            and [(r["task_id"], r["validator"]) for r in rows]
            == [(tid, v) for tid in ids for v in selected],
            "academic_request_set",
        )
        for r in rows:
            require(
                isinstance(r["request_sha256"], str)
                and HEX.fullmatch(r["request_sha256"])
                and isinstance(r["payload_sha256"], str)
                and HEX.fullmatch(r["payload_sha256"])
                and positive(r["request_bytes"])
                and r["request_bytes"] <= policy.max_request_bytes
                and positive(r["reservation_floor"])
                and r["reservation_floor"]
                == r["request_bytes"] + validators[r["validator"]].max_output_tokens
                and positive(r["reserved_tokens"])
                and r["reserved_tokens"] == r["reservation_floor"] + policy.reservation_margin
                and r["reserved_tokens"] <= policy.minute_tokens,
                "academic_reservation",
            )
        require(
            len({r["request_sha256"] for r in rows}) == policy.max_requests
            and sum(r["reserved_tokens"] for r in rows) == policy.reserved_tokens
            and all(
                len({r["payload_sha256"] for r in rows if r["task_id"] == tid}) == 1 for tid in ids
            ),
            "academic_reservation",
        )
        return report

    def verify_reconstruction(self, report):
        """Check the live source reconstruction metadata against pinned evidence."""
        frozen = self.validate_plan()
        require(encode(report) == encode(frozen), "academic_reconstruction_mismatch")
        return frozen

    def build_reservations(self, prepared):
        """Bind only exact frozen requests, not a live claim or authorization."""
        report = self.validate_plan()
        prepared = tuple(prepared)
        require(len(prepared) == self.profile.policy.max_requests, "academic_request_set")
        expected = {(r["task_id"], r["validator"]): r for r in report["requests"]}
        reservations = {}
        for p in prepared:
            r = expected.pop((p.task_id, p.validator.id), None)
            require(
                r is not None
                and p.scope == self.profile.scope
                and p.source_sha256 == self.profile.source_sha256
                and p.tasks_sha256 == self.profile.tasks_sha256
                and p.validator == self.get_validators()[r["validator"]]
                and p.protocol_sha256 == self.get_protocol()[1]
                and p.payload_sha256 == r["payload_sha256"]
                and p.identity["request_sha256"] == r["request_sha256"]
                and len(p.body) == r["request_bytes"],
                "academic_request_binding",
            )
            # Rebuild from the pinned descriptions; the body alone is not authority.
            payload = json.loads(json.loads(p.body)["messages"][1]["content"])
            descriptions = self.method.extract_payload_descriptions(payload)
            require(
                p == self.prepare_review(r["validator"], p.task_id, descriptions),
                "academic_request_binding",
            )
            reservations[r["request_sha256"]] = r["reserved_tokens"]
        require(not expected, "academic_request_set")
        return reservations

    def _source_descriptions(self, source_stream, verify_node):
        tasks = self.get_tasks()
        nodes, groups = self.method.collect_descriptors(tasks)
        found = {}

        def consume(row):
            ident = row["identifier"]
            if ident in nodes:
                require(ident not in found, "source_duplicate")
                found[ident] = verify_node(
                    nodes[ident], row["properties"], source_version=self.profile.source_version
                )

        source_stream(consume, self.profile.source_sha256, url=self.profile.source_url)
        require(set(found) == set(nodes), "source_missing")
        return tasks, groups, found, len(nodes)

    def _prepare_requests(self, task_id, descriptions, validators):
        return [self.prepare_review(v, task_id, descriptions) for v in validators]

    def reconstruct(self, source_stream, verify_node):
        """Rebuild the pinned plan from its source without inference or writes."""
        tasks, groups, found, descriptor_count = self._source_descriptions(
            source_stream, verify_node
        )
        self.validate_plan()
        selected = list(self.get_validators())
        prepared = []
        rows = []
        policy = self.profile.policy
        for task in tasks:
            tid = task["task_id"]
            descriptions = {k: found[k] for k in groups[tid]}
            for p in self._prepare_requests(tid, descriptions, selected):
                floor = len(p.body) + p.validator.max_output_tokens
                rows.append(
                    {
                        "task_id": tid,
                        "validator": p.validator.id,
                        "payload_sha256": p.payload_sha256,
                        "request_sha256": p.identity["request_sha256"],
                        "request_bytes": len(p.body),
                        "reservation_floor": floor,
                        "reserved_tokens": floor + policy.reservation_margin,
                    }
                )
                prepared.append(p)
        report = {
            "schema": PREPARATION_SCHEMA,
            "version": PREPARATION_VERSION,
            "mode": "prepared_plan",
            "experiment_id": self.profile.experiment_id,
            "source_sha256": self.profile.source_sha256,
            "task_ids": [t["task_id"] for t in tasks],
            "descriptor_count": descriptor_count,
            "requests": rows,
            "provider_calls": 0,
            "canonical_changes": 0,
            "execution_authorized": False,
        }
        self.verify_reconstruction(report)
        self.build_reservations(prepared)
        return report, tuple(prepared)

    def build_receipt_contexts(self):
        tasks = {t["task_id"]: t for t in self.get_tasks()}
        protocol_hash = self.get_protocol()[1]
        views = {}
        attempts = []
        for row in self.validate_plan()["requests"]:
            p = self.get_validators()[row["validator"]]
            task = tasks[row["task_id"]]
            primary, ids = self.method.get_evidence_ids(task)
            identity = {
                "protocol_id": self.profile.protocol_id,
                "protocol_sha256": protocol_hash,
                "scope": self.profile.scope,
                "task_id": row["task_id"],
                "source_sha256": self.profile.source_sha256,
                "tasks_sha256": self.profile.tasks_sha256,
                "payload_sha256": row["payload_sha256"],
                "validator_id": p.id,
                "provider": p.provider.id,
                "model": p.model.name,
                "request_sha256": row["request_sha256"],
            }
            views[row["request_sha256"]] = ReceiptContext(identity, p, primary, tuple(sorted(ids)))
            attempts.append({"identity": identity, "reserved_tokens": row["reserved_tokens"]})
        return views, sorted(attempts, key=lambda a: a["identity"]["request_sha256"])

    def validate_identity(self, i):
        """A production journal may contain only the exact pinned request identities."""
        views, _ = self.build_receipt_contexts()
        view = views.get(i["request_sha256"])
        require(view is not None and i == view.identity, "journal_profile_request")
