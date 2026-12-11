import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from auditor.models.integrity import digest
from auditor.models.integrity import ValidationError
from auditor.tests.fixtures import pilot_validators
from auditor.tests.fixtures import prepare_synthetic
from auditor.tests.fixtures import receipt_contexts
from auditor.tests.fixtures import validate_plan
from auditor.tests.fixtures import pilot_store
from auditor.tests.fixtures import AcademicLiveFixture
from auditor.tests.fixtures import EXPERIMENT
import copy
from unittest.mock import patch
from auditor.tests.fixtures import verify_reconstruction
from auditor.tests.fixtures import RESERVED_TOKENS
from auditor.tests.fixtures import protocol
from auditor.tests.fixtures import tasks
from auditor.tests.fixtures import prepare_review
from auditor.tests.fixtures import render_payload
from auditor.models.integrity import encode


class TestExperiment(unittest.TestCase):
    def _setup_current_profile(self):
        from pathlib import Path
        from auditor.tests.profile_fixture import ProfileFixture

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = ProfileFixture(self.root)
        self.entry = self.fixture.entry
        self.experiment = self.fixture.experiment
        self.profile = self.experiment.profile

    def _setup_multi_agent(self):
        self.g, self.q, self.s = [prepare_synthetic(n) for n in pilot_validators()]
        self.all = [self.g, self.q, self.s]

    def _setup_public_training_policy(self):
        self.tasks=tasks()
        self.tid=self.tasks[0]["task_id"]
        self.render=patch("auditor.protocols.academic_alignment.render_payload",
            return_value=({"fixture":True},("A","B"),("A","B")))
        self.render_mock=self.render.start()
        self.addCleanup(self.render.stop)

    def test_receipt_contexts_depend_only_on_pinned_inputs(self):
        before = receipt_contexts()
        manifest = validate_plan()
        fixture = AcademicLiveFixture()
        bundle = fixture.observed()
        expected = pilot_store()._validate_result(bundle, fixture.batch, fixture.head)
        self.assertEqual(EXPERIMENT.receipt_contexts(), before)
        self.assertEqual(validate_plan(), manifest)
        self.assertEqual(pilot_store()._validate_result(bundle, fixture.batch, fixture.head), expected)

    def test_validate_plan_checks_pinned_coverage(self):
        report = validate_plan()
        self.assertEqual(len(report["requests"]), 12)
        self.assertEqual(sum(r["reserved_tokens"] for r in report["requests"]), RESERVED_TOKENS)
        self.assertEqual(verify_reconstruction(report), report)
        self.assertFalse(report["execution_authorized"])

    def test_verify_reconstruction_rejects_changed_metadata(self):
        for field in ("request_sha256", "reserved_tokens", "payload_sha256"):
            report = copy.deepcopy(validate_plan())
            report["requests"][0][field] = "changed"
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValidationError, "academic_reconstruction_mismatch"):
                    verify_reconstruction(report)

    def test_receipt_contexts_bind_exact_metadata(self):
        views,attempts=receipt_contexts()
        self.assertEqual(len(views),12)
        self.assertEqual(sum(a["reserved_tokens"] for a in attempts),RESERVED_TOKENS)
        for a in attempts:
            p=views[a["identity"]["request_sha256"]]
            self.assertEqual(p.identity,a["identity"])
            self.assertTrue(set(p.primary_ids)<=set(p.evidence_ids))
            self.assertFalse(hasattr(p,"body"))

    def test_init_rejects_mismatched_inputs_and_policy(self):
        from dataclasses import replace
        from auditor.services.experiment import Experiment
        experiment = EXPERIMENT
        p = experiment.profile
        cases = (
            (dict(protocol_id="wrong"), "profile_validator_binding"),
            (dict(source_sha256="0"*64), "experiment_preparation"),
            (dict(tasks_sha256="0"*64), "profile_task_digest"),
            (dict(validators=p.validators[:-1]), "academic_request_set"),
            (dict(preparation_bytes=p.preparation_bytes + b" "), "profile_evidence_digest"),
            (dict(policy=replace(p.policy, minute_tokens=1)), "academic_reservation"),
            (dict(source_version="other"), "profile_source_version"),
        )
        for changes, error in cases:
            with self.subTest(changes=list(changes)), self.assertRaisesRegex(ValidationError, error):
                Experiment(replace(p, **changes), experiment.method)

    def test_reconstruct_uses_pinned_version_and_url(self):
        experiment = EXPERIMENT
        profile = experiment.profile
        def reader(consume, sha, *, url):
            self.assertEqual(sha, profile.source_sha256)
            self.assertEqual(url, profile.source_url)
            # Missing source descriptors must fail before any request is built.
        with patch("common.RELEASE", "unrelated-release"), self.assertRaisesRegex(ValidationError, "source_missing"):
            experiment.reconstruct(reader, lambda node, props, **kw: self.fail("unexpected record"))

    def test_validate_plan_checks_coverage_and_budget(self):
        self._setup_current_profile()
        from auditor.models.integrity import encode
        p = self.profile.policy
        report = self.experiment.validate_plan()
        views, attempts = self.experiment.receipt_contexts()
        task = self.fixture.tasks[0]
        rows = self.fixture.rows
        count = len(rows)
        self.assertEqual((len(views), len(attempts), p.max_requests), (count, count, count))
        self.assertEqual(sum(r["reserved_tokens"] for r in attempts), p.reserved_tokens)
        self.assertEqual(max(r["reserved_tokens"] for r in attempts),
                         max(r["reservation_floor"] for r in rows) + p.reservation_margin)
        self.assertEqual(p.paid_budget, 0)
        self.assertEqual(report["descriptor_count"], len(self.experiment.method.descriptors([task])[0]))
        self.assertIs(report["execution_authorized"], False)
        self.assertEqual(set(views), {r["request_sha256"] for r in rows})
        self.assertEqual(self.profile.selected_tasks_bytes, encode([task]))
        self.assertEqual(json.loads(self.profile.protocol_bytes), self.fixture.protocol)
        altered = copy.deepcopy(report)
        altered["requests"][0]["request_sha256"] = "0"*64
        with self.assertRaisesRegex(ValidationError, "academic_reconstruction_mismatch"):
            self.experiment.verify_reconstruction(altered)

    def test_init_rejects_invalid_policy_and_request_metadata(self):
        self._setup_current_profile()
        from dataclasses import replace
        from auditor.models.integrity import encode
        from auditor.services.experiment import Experiment
        p = self.profile
        for changes in (dict(max_batch_seconds=1), dict(spacing_seconds=1),
                        dict(max_requests=p.policy.max_requests+1), dict(reserved_tokens=p.policy.reserved_tokens+1),
                        dict(minute_tokens=1), dict(paid_budget=1)):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                Experiment(replace(p, policy=replace(p.policy, **changes)), self.experiment.method)
        for field, value in (("reserved_tokens", True), ("request_bytes", 0),
                             ("payload_sha256", "invalid"), ("validator", "wrong")):
            report = self.experiment.validate_plan()
            report["requests"][0][field] = value
            raw = encode(report)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.subTest(field=field), self.assertRaises(ValidationError):
                Experiment(replace(p, preparation_bytes=raw, preparation_blob=pin),
                           self.experiment.method)

    def test_validate_plan_binds_order_coverage_and_source(self):
        self._setup_current_profile()
        from dataclasses import replace
        from auditor.models.integrity import encode
        from auditor.services.experiment import Experiment

        profile = self.profile
        report = self.experiment.validate_plan()
        self.assertNotIn("preparation_schema", self.fixture.document)
        self.assertNotIn("request_validators", report)
        self.assertEqual(report["version"], 2)
        self.assertEqual([(r["task_id"], r["validator"]) for r in report["requests"]],
                         [(tid, v.id) for tid in report["task_ids"] for v in profile.validators])
        candidates = [
            (dict(report, version=1), "experiment_preparation"),
            (dict(report, version=True), "experiment_preparation"),
            (dict(report, request_validators=[v.id for v in profile.validators]), "experiment_preparation"),
            (dict(report, experiment_id="another-experiment"), "experiment_preparation"),
            (dict(report, source_sha256="0"*64), "experiment_preparation"),
            (dict(report, requests=list(reversed(report["requests"]))), "academic_request_set"),
            (dict(report, requests=[report["requests"][0]] * len(report["requests"])), "academic_request_set"),
            (dict(report, requests=report["requests"][:-1]), "academic_request_set"),
        ]
        for changed, error in candidates:
            raw = encode(changed)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.subTest(error=error, changed=changed), self.assertRaisesRegex(ValidationError, error):
                Experiment(replace(profile, preparation_bytes=raw, preparation_blob=pin),
                           self.experiment.method)
        with self.assertRaisesRegex(ValidationError, "academic_request_set"):
            Experiment(replace(profile, validators=tuple(reversed(profile.validators))),
                       self.experiment.method)

    def test_reconstruct_rebuilds_complete_profile_without_trial_evidence(self):
        self._setup_current_profile()
        from auditor.tests.profile_fixture import ProfileFixture
        with tempfile.TemporaryDirectory() as d:
            fixture = ProfileFixture(d, task_count=4)
            experiment = fixture.experiment
            report, prepared = experiment.reconstruct(fixture.source_stream, fixture.verify_node)
            self.assertEqual(report, fixture.document["preparation"])
            self.assertEqual(len(prepared), 12)
            self.assertEqual(set(experiment.reservations(prepared)),
                             {r["request_sha256"] for r in fixture.rows})
            self.assertEqual(len(experiment.receipt_contexts()[0]), 12)
            fixture.source_rows[0]["properties"]["description"] = "altered"
            with self.assertRaisesRegex(ValidationError, "fixture_description_binding"):
                experiment.reconstruct(fixture.source_stream, fixture.verify_node)

    def test_reconstruct_rejects_missing_descriptors(self):
        self._setup_current_profile()
        with self.assertRaisesRegex(ValidationError, "source_missing"):
            self.experiment.reconstruct(lambda *a, **k: None, None)

    def test_prepare_binds_prompt_schema_and_request_bytes(self):
        self._setup_multi_agent()
        g, o = (json.loads(p.body) for p in (self.g, self.q))
        self.assertEqual(g["messages"], o["messages"])
        self.assertEqual(g["response_format"], o["response_format"])
        self.assertEqual(g["response_format"], protocol()[0]["response_format"])
        self.assertEqual(self.g.payload_sha256, self.q.payload_sha256)
        self.assertNotEqual(self.g.identity["request_sha256"], self.q.identity["request_sha256"])
        self.assertEqual(self.g.identity["request_sha256"], digest(self.g.body))
        self.assertFalse(g["stream"])
        self.assertEqual(g["reasoning_effort"], "low")
        self.assertEqual(o["reasoning_effort"], "low")
        self.assertEqual(o["max_completion_tokens"], 500)
        self.assertNotIn("provider", o)
        m = json.loads(self.s.body)
        self.assertEqual(m["messages"], g["messages"])
        self.assertEqual(m["response_format"], g["response_format"])
        self.assertEqual(m["max_completion_tokens"], o["max_completion_tokens"])
        self.assertEqual(self.s.validator.provider.id, self.q.validator.provider.id)
        self.assertNotEqual(self.s.validator.id, self.q.validator.id)
        self.assertNotEqual(self.s.validator.model.name, self.q.validator.model.name)
        self.assertEqual(len({p.identity["request_sha256"] for p in self.all}), 3)
        self.assertEqual(len({p.payload_sha256 for p in self.all}), 1)
        self.assertNotIn("Add two integers", repr(self.g))

    def test_prepare_review_rejects_outside_task_and_missing_descriptions(self):
        self.assertEqual(len(tasks()), 4)
        with self.assertRaisesRegex(ValidationError, "task_outside_experiment"):
            prepare_review("validator-a", "unknown", {})
        with self.assertRaisesRegex(ValidationError, "description_digest"):
            prepare_review("validator-a", tasks()[0]["task_id"], {})

    def test_prepare_review_rejects_public_training(self):
        self._setup_public_training_policy()
        for name in pilot_validators():
            p=prepare_review(name,self.tid,{})
            self.assertNotIn("provider",json.loads(p.body))
            with self.assertRaisesRegex(ValidationError,"public_training_provider"):
                prepare_review(name,self.tid,{},public_training=True)

    def test_prepare_review_rejects_invalid_opt_in_and_task(self):
        self._setup_public_training_policy()
        with self.assertRaisesRegex(ValidationError,"task_outside_experiment"):
            prepare_review("validator-a","other",{},public_training=True)
        with self.assertRaisesRegex(ValidationError,"public_training_policy"):
            prepare_review("validator-a",self.tid,{},public_training="yes")
        with self.assertRaisesRegex(ValidationError,"unsupported_configuration"):
            prepare_review("unknown-model",self.tid,{})

    def test_prepare_review_rejects_public_training_despite_source_rights(self):
        self._setup_public_training_policy()
        for key,value in (("license","unknown"),("attribution",""),("source_version","other")):
            tasks=copy.deepcopy(self.tasks)
            tasks[0]["washington"]["node"][key]=value
            with patch("auditor.services.experiment.Experiment.tasks",return_value=tasks):
                with self.assertRaisesRegex(ValidationError,"public_training_provider"):
                    prepare_review("validator-a",self.tid,{},public_training=True)
        self.render_mock.assert_not_called()
