import copy
import json
import tempfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest
from features.auditor.auditor_utils import ValidationError, digest, encode
from features.auditor.tests.fixtures import (
    EXPERIMENT,
    RESERVED_TOKENS,
    ExecutionFixture,
    reviewed_journal,
)


class TestExperimentService:
    def _setup_current_profile(self, request):
        from features.auditor.tests.profile_fixture import ProfileFixture

        directory = tempfile.TemporaryDirectory()
        request.addfinalizer(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = ProfileFixture(self.root)
        self.entry = self.fixture.entry
        self.experiment = self.fixture.experiment
        self.profile = self.experiment.profile

    def _setup_multi_agent(self):
        self.g, self.q, self.s = [
            EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()
        ]
        self.all = [self.g, self.q, self.s]

    def _setup_public_training_policy(self, request):
        self.tasks = EXPERIMENT.get_tasks()
        self.tid = self.tasks[0]["task_id"]
        self.render = patch(
            "features.auditor.protocols.academic_alignment.render_payload",
            return_value=({"fixture": True}, ("A", "B"), ("A", "B")),
        )
        self.render_mock = self.render.start()
        request.addfinalizer(self.render.stop)

    def test_receipt_contexts_depend_only_on_pinned_inputs(self):
        before = EXPERIMENT.build_receipt_contexts()
        manifest = EXPERIMENT.validate_plan()
        fixture = ExecutionFixture()
        bundle = fixture.observed()
        expected = reviewed_journal().checks.result(bundle, fixture.batch, fixture.head)
        assert EXPERIMENT.build_receipt_contexts() == before
        assert EXPERIMENT.validate_plan() == manifest
        assert reviewed_journal().checks.result(bundle, fixture.batch, fixture.head) == expected

    def test_validate_plan_checks_pinned_coverage(self):
        report = EXPERIMENT.validate_plan()
        assert len(report["requests"]) == 12
        assert sum(r["reserved_tokens"] for r in report["requests"]) == RESERVED_TOKENS
        assert EXPERIMENT.verify_reconstruction(report) == report
        assert not report["execution_authorized"]

    def test_verify_reconstruction_rejects_changed_metadata(self, subtests):
        for field in ("request_sha256", "reserved_tokens", "payload_sha256"):
            report = copy.deepcopy(EXPERIMENT.validate_plan())
            report["requests"][0][field] = "changed"
            with subtests.test(field=field):
                with pytest.raises(ValidationError, match="academic_reconstruction_mismatch"):
                    EXPERIMENT.verify_reconstruction(report)

    def test_receipt_contexts_bind_exact_metadata(self):
        contexts, attempts = EXPERIMENT.build_receipt_contexts()

        assert len(contexts) == 12
        assert sum(attempt["reserved_tokens"] for attempt in attempts) == 37848
        for attempt in attempts:
            identity = attempt["identity"]
            context = contexts[identity["request_sha256"]]

            assert context.identity == identity
            assert set(context.primary_ids) <= set(context.evidence_ids)
            assert not hasattr(context, "body")

    def test_init_rejects_mismatched_inputs_and_policy(self, subtests):
        from features.auditor.experiment import ExperimentService

        experiment = EXPERIMENT
        p = experiment.profile
        cases = (
            (dict(protocol_id="wrong"), "profile_validator_binding"),
            (dict(source_sha256="0" * 64), "experiment_preparation"),
            (dict(tasks_sha256="0" * 64), "profile_task_digest"),
            (dict(validators=p.validators[:-1]), "academic_request_set"),
            (dict(preparation_bytes=p.preparation_bytes + b" "), "profile_evidence_digest"),
            (dict(policy=replace(p.policy, minute_tokens=1)), "academic_reservation"),
            (dict(source_version="other"), "profile_source_version"),
        )
        for changes, error in cases:
            with (
                subtests.test(changes=list(changes)),
                pytest.raises(ValidationError, match=error),
            ):
                ExperimentService(replace(p, **changes), experiment.method)

    def test_reconstruct_uses_pinned_version_and_url(self):
        experiment = EXPERIMENT
        profile = experiment.profile

        def reader(consume, sha, *, url):
            assert sha == profile.source_sha256
            assert url == profile.source_url
            # Missing source descriptors must fail before any request is built.

        with pytest.raises(ValidationError, match="source_missing"):
            experiment.reconstruct(reader, lambda node, props, **kw: pytest.fail("unexpected record"))

    def test_validate_plan_checks_coverage_and_budget(self, request):
        self._setup_current_profile(request)
        p = self.profile.policy
        report = self.experiment.validate_plan()
        views, attempts = self.experiment.build_receipt_contexts()
        task = self.fixture.tasks[0]
        rows = self.fixture.rows
        count = len(rows)
        assert (len(views), len(attempts), p.max_requests) == (count, count, count)
        assert sum(r["reserved_tokens"] for r in attempts) == p.reserved_tokens
        assert (
            max(r["reserved_tokens"] for r in attempts) == max(r["reservation_floor"] for r in rows) + p.reservation_margin
        )
        assert p.paid_budget == 0
        assert report["descriptor_count"] == 2
        assert report["execution_authorized"] is False
        assert set(views) == {r["request_sha256"] for r in rows}
        assert self.profile.selected_tasks_bytes == encode([task])
        assert json.loads(self.profile.protocol_bytes) == self.fixture.protocol

    def test_init_rejects_invalid_policy_and_request_metadata(self, request, subtests):
        self._setup_current_profile(request)
        from features.auditor.auditor_utils import encode
        from features.auditor.experiment import ExperimentService

        p = self.profile
        for changes in (
            dict(max_batch_seconds=1),
            dict(spacing_seconds=1),
            dict(max_requests=p.policy.max_requests + 1),
            dict(reserved_tokens=p.policy.reserved_tokens + 1),
            dict(minute_tokens=1),
            dict(paid_budget=1),
        ):
            with subtests.test(changes=changes), pytest.raises(ValidationError):
                ExperimentService(
                    replace(p, policy=replace(p.policy, **changes)), self.experiment.method
                )
        for field, value in (
            ("reserved_tokens", True),
            ("request_bytes", 0),
            ("payload_sha256", "invalid"),
            ("validator", "wrong"),
        ):
            report = self.experiment.validate_plan()
            report["requests"][0][field] = value
            raw = encode(report)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with subtests.test(field=field), pytest.raises(ValidationError):
                ExperimentService(
                    replace(p, preparation_bytes=raw, preparation_blob=pin), self.experiment.method
                )

    def test_validate_plan_binds_order_coverage_and_source(self, request, subtests):
        self._setup_current_profile(request)
        from features.auditor.auditor_utils import encode
        from features.auditor.experiment import ExperimentService

        profile = self.profile
        report = self.experiment.validate_plan()
        assert "preparation_schema" not in self.fixture.document
        assert "request_validators" not in report
        assert report["version"] == 2
        assert (
            [(r["task_id"], r["validator"]) for r in report["requests"]] == [(tid, v.id) for tid in report["task_ids"] for v in profile.validators]
        )
        candidates = [
            (dict(report, version=1), "experiment_preparation"),
            (dict(report, version=True), "experiment_preparation"),
            (
                dict(report, request_validators=[v.id for v in profile.validators]),
                "experiment_preparation",
            ),
            (dict(report, experiment_id="another-experiment"), "experiment_preparation"),
            (dict(report, source_sha256="0" * 64), "experiment_preparation"),
            (dict(report, requests=list(reversed(report["requests"]))), "academic_request_set"),
            (
                dict(report, requests=[report["requests"][0]] * len(report["requests"])),
                "academic_request_set",
            ),
            (dict(report, requests=report["requests"][:-1]), "academic_request_set"),
        ]
        for changed, error in candidates:
            raw = encode(changed)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with (
                subtests.test(error=error, changed=changed),
                pytest.raises(ValidationError, match=error),
            ):
                ExperimentService(
                    replace(profile, preparation_bytes=raw, preparation_blob=pin),
                    self.experiment.method,
                )
        with pytest.raises(ValidationError, match="academic_request_set"):
            ExperimentService(
                replace(profile, validators=tuple(reversed(profile.validators))),
                self.experiment.method,
            )

    def test_reconstruct_rebuilds_complete_profile_without_trial_evidence(self):
        from features.auditor.tests.profile_fixture import ProfileFixture

        with tempfile.TemporaryDirectory() as d:
            fixture = ProfileFixture(d, task_count=4)
            experiment = fixture.experiment
            report, prepared = experiment.reconstruct(fixture.source_stream, fixture.verify_node)
            assert report == fixture.document["preparation"]
            assert len(prepared) == 12
            reservations = experiment.build_reservations(prepared)
            assert set(reservations) == {r["request_sha256"] for r in fixture.rows}
            assert len(experiment.build_receipt_contexts()[0]) == 12
            fixture.source_rows[0]["properties"]["description"] = "altered"
            with pytest.raises(ValidationError, match="fixture_description_binding"):
                experiment.reconstruct(fixture.source_stream, fixture.verify_node)

    def test_reconstruct_rejects_missing_descriptors(self, request):
        self._setup_current_profile(request)
        with pytest.raises(ValidationError, match="source_missing"):
            self.experiment.reconstruct(lambda *a, **k: None, None)

    def test_prepare_binds_prompt_schema_and_request_bytes(self):
        self._setup_multi_agent()
        g, o = (json.loads(p.body) for p in (self.g, self.q))
        assert g["messages"] == o["messages"]
        assert g["response_format"] == o["response_format"]
        assert g["response_format"] == EXPERIMENT.get_protocol()[0]["response_format"]
        assert self.g.payload_sha256 == self.q.payload_sha256
        assert self.g.identity["request_sha256"] != self.q.identity["request_sha256"]
        assert self.g.identity["request_sha256"] == digest(self.g.body)
        assert not g["stream"]
        assert g["reasoning_effort"] == "low"
        assert o["reasoning_effort"] == "low"
        assert o["max_completion_tokens"] == 500
        assert "provider" not in o
        m = json.loads(self.s.body)
        assert m["messages"] == g["messages"]
        assert m["response_format"] == g["response_format"]
        assert m["max_completion_tokens"] == o["max_completion_tokens"]
        assert self.s.validator.provider.id == self.q.validator.provider.id
        assert self.s.validator.id != self.q.validator.id
        assert self.s.validator.model.name != self.q.validator.model.name
        assert len({p.identity["request_sha256"] for p in self.all}) == 3
        assert len({p.payload_sha256 for p in self.all}) == 1
        assert "Add two integers" not in repr(self.g)

    def test_prepare_review_rejects_outside_task_and_missing_descriptions(self):
        assert len(EXPERIMENT.get_tasks()) == 4
        with pytest.raises(ValidationError, match="task_outside_experiment"):
            EXPERIMENT.prepare_review("validator-a", "unknown", {})
        with pytest.raises(ValidationError, match="description_digest"):
            EXPERIMENT.prepare_review("validator-a", EXPERIMENT.get_tasks()[0]["task_id"], {})

    def test_prepare_review_rejects_public_training(self, request):
        self._setup_public_training_policy(request)
        for name in EXPERIMENT.get_validators():
            p = EXPERIMENT.prepare_review(name, self.tid, {})
            assert "provider" not in json.loads(p.body)
            with pytest.raises(ValidationError, match="public_training_provider"):
                EXPERIMENT.prepare_review(name, self.tid, {}, public_training=True)

    def test_prepare_review_rejects_invalid_opt_in_and_task(self, request):
        self._setup_public_training_policy(request)
        with pytest.raises(ValidationError, match="task_outside_experiment"):
            EXPERIMENT.prepare_review("validator-a", "other", {}, public_training=True)
        with pytest.raises(ValidationError, match="public_training_policy"):
            EXPERIMENT.prepare_review("validator-a", self.tid, {}, public_training="yes")
        with pytest.raises(ValidationError, match="unsupported_configuration"):
            EXPERIMENT.prepare_review("unknown-model", self.tid, {})

    def test_prepare_review_rejects_public_training_despite_source_rights(self, request):
        self._setup_public_training_policy(request)
        for key, value in (
            ("license", "unknown"),
            ("attribution", ""),
            ("source_version", "other"),
        ):
            tasks = copy.deepcopy(self.tasks)
            tasks[0]["left"]["node"][key] = value
            with patch(
                "features.auditor.experiment.experiment_service.ExperimentService.get_tasks",
                return_value=tasks,
            ):
                with pytest.raises(ValidationError, match="public_training_provider"):
                    EXPERIMENT.prepare_review("validator-a", self.tid, {}, public_training=True)
        self.render_mock.assert_not_called()
