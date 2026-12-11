from copy import deepcopy
from pathlib import Path
import unittest
from auditor.tests.fixtures import WORKFLOW, JOB, observe_workflow, attach_observed_receipt, build_publication, pilot_store
from auditor.tests.fixtures import receipt_lines, validate_live_bundle
from auditor.models.integrity import ValidationError
from auditor.models.integrity import digest, encode
from auditor.tests.fixtures import AcademicLiveFixture

class AcademicLiveTests(unittest.TestCase):
    def setUp(self):
        self.fixture = AcademicLiveFixture()

    def test_authenticated_delivery_format_and_pointer(self):
        bundle=self.fixture.observed()
        self.assertEqual((bundle["schema"], bundle["version"]), ("execution-results", 2))
        self.assertTrue(all(line.startswith("AUDITOR-LIVE-RECEIPT ")
            for line in receipt_lines(self.fixture.runner,self.fixture.batch,self.fixture.head)))
        totals=validate_live_bundle(bundle,self.fixture.batch,self.fixture.head)
        self.assertEqual((totals["provisional"],totals["not_run"]),(2,10))
        state,pointer=build_publication(self.fixture.claimed,self.fixture.head,bundle,
            now="2026-01-01T00:10:00+00:00")
        self.assertEqual(state["batches"][-1]["result"],pointer)
        self.assertEqual(pointer["bundle_sha256"],digest(encode(bundle)))
        self.assertEqual(pilot_store()._validate_result(bundle,self.fixture.batch,self.fixture.head),totals)
    def test_profile_result_limit_applies_to_runner_and_observed_bundle(self):
        from dataclasses import replace
        from auditor.tests.fixtures import EXPERIMENT, IDENTITY
        from auditor.services.publication import validate_runner_bundle, validate_live_bundle
        runner = self.fixture.runner
        bundle = self.fixture.observed()
        def limited(size):
            return replace(EXPERIMENT, profile=replace(EXPERIMENT.profile,
                policy=replace(EXPERIMENT.profile.policy, max_result_bytes=size)))
        with self.assertRaisesRegex(ValidationError, "result_size"):
            validate_runner_bundle(runner, self.fixture.batch, self.fixture.head,
                experiment=limited(len(encode(runner))-1))
        with self.assertRaisesRegex(ValidationError, "result_size"):
            validate_live_bundle(bundle, self.fixture.batch, self.fixture.head,
                experiment=limited(len(encode(bundle))-1), identity=IDENTITY)

    def test_reject_untrusted_receipt_modes_and_spacing(self):
        for mode in ("rehearsal","mock"):
            with self.assertRaises(ValidationError):
                self.fixture.observed(dict(self.fixture.runner,mode=mode))
        altered=deepcopy(self.fixture.runner)
        altered["ledger"][1]["reserved_at"]="2026-01-01T00:04:02+00:00"
        with self.assertRaisesRegex(ValidationError,"result_live_spacing"):
            self.fixture.observed(altered)
        altered=deepcopy(self.fixture.runner)
        altered["records"][0]["decision"]["rationale"]="OFFLINE FIXTURE ONLY"
        with self.assertRaisesRegex(ValidationError,"result_fixture_marker"):
            self.fixture.observed(altered)
    def test_live_completion_must_precede_approval_expiry(self):
        # The final attempted request may start within the window but finish
        # at or after its expiry. Neither case may be published as live.
        for finished_at in ("2026-01-01T01:00:00+00:00",
                            "2026-01-01T01:00:00.000001+00:00"):
            with self.subTest(finished_at=finished_at):
                altered=deepcopy(self.fixture.runner)
                altered["ledger"][1]["finished_at"]=finished_at
                with self.assertRaisesRegex(ValidationError,"result_live_expiry"):
                    self.fixture.observed(altered)
                # Unknown outcomes must not bypass the deadline either.
                altered["records"][1]={"identity":altered["records"][1]["identity"],
                    "status":"transport_unknown_outcome"}
                altered["ledger"][1].update(status="unknown",receipt={
                    "status":"transport_unknown_outcome","usage":None,
                    "response_sha256":None,"reservation_exceeded":False})
                with self.assertRaisesRegex(ValidationError,"result_live_expiry"):
                    self.fixture.observed(altered)
        valid=deepcopy(self.fixture.runner)
        valid["ledger"][1]["finished_at"]="2026-01-01T00:59:59.999999+00:00"
        self.assertEqual(validate_live_bundle(self.fixture.observed(valid),self.fixture.batch,self.fixture.head)["provisional"],2)
    def test_reject_missing_or_duplicate_log_chunks(self):
        lines=receipt_lines(self.fixture.runner,self.fixture.batch,self.fixture.head)
        for rows in (lines[:-1],lines+lines,lines[::-1]):
            with self.assertRaises(ValidationError):
                attach_observed_receipt("\n".join(rows),batch=self.fixture.batch,claim_commit=self.fixture.head,
                    observation=self.fixture.final_observation)
        bundle=self.fixture.observed()
        bundle["origin"]["run_id"]="124"
        with self.assertRaises(ValidationError):
            validate_live_bundle(bundle,self.fixture.batch,self.fixture.head)
    def test_live_receipt_rejects_untrusted_origin_fields(self):
        for key,value in (("workflow","other"),("job","verify"),
                          ("run_attempt",2),("run_attempt",True),("job_id","0"),
                          ("receipt_sha256","f"*64),("execution_authorized",True)):
            bundle=self.fixture.observed()
            bundle["origin"][key]=value
            with self.subTest(field=key,value=value),self.assertRaises(ValidationError):
                validate_live_bundle(bundle,self.fixture.batch,self.fixture.head)

    def test_receipt_cannot_switch_jobs_after_claim(self):
        job=dict(self.fixture.final_job,id=457,url=self.fixture.final_job["url"].replace("/456","/457"))
        other=observe_workflow(self.fixture.final_run,job,run_id=self.fixture.binding["run_id"],
            activation_sha=self.fixture.binding["activation_sha"],phase="finalize")
        with self.assertRaisesRegex(ValidationError,"controller_observed_job_changed"):
            attach_observed_receipt("\n".join(receipt_lines(self.fixture.runner,self.fixture.batch,self.fixture.head)),
                batch=self.fixture.batch,claim_commit=self.fixture.head,observation=other)

    def test_unobserved_receipt_cannot_be_read_or_published(self):
        state=deepcopy(self.fixture.claimed)
        batch=state["batches"][-1]
        del batch["claim"]["observation"]
        bundle=self.fixture.observed()
        for validate in (validate_live_bundle, pilot_store()._validate_result):
            with self.assertRaisesRegex(ValidationError,"controller_observation"):
                validate(bundle,batch,self.fixture.head)
        with self.assertRaisesRegex(ValidationError,"controller_observation"):
            build_publication(state,self.fixture.head,bundle,now="2026-01-01T00:10:00+00:00")
        with self.assertRaisesRegex(ValidationError,"controller_observation"):
            self.fixture.check_claim_readback(after=(self.fixture.head,state))

    def test_unsupported_receipt_format_cannot_be_read_or_published(self):
        original=self.fixture.observed()
        runner={k:v for k,v in original.items() if k not in ("origin","version")}
        runner["schema"]="unsupported-execution-results"
        invalid={**runner,"origin":dict(original["origin"],receipt_sha256=digest(encode(runner)))}
        with self.assertRaisesRegex(ValidationError,"result_schema"):
            pilot_store()._validate_result(invalid,self.fixture.batch,self.fixture.head)
        with self.assertRaisesRegex(ValidationError,"result_schema"):
            build_publication(self.fixture.claimed,self.fixture.head,invalid,
                                  now="2026-01-01T00:10:00+00:00")
        with self.assertRaisesRegex(ValidationError,"result_schema"):
            receipt_lines(runner,self.fixture.batch,self.fixture.head)
        from auditor.adapters.github import encode_receipt_lines
        with self.assertRaisesRegex(ValidationError,"result_schema"):
            attach_observed_receipt("\n".join(encode_receipt_lines(runner)),
                batch=self.fixture.batch,claim_commit=self.fixture.head,
                observation=self.fixture.final_observation)

    def test_current_schema_is_strict_and_old_marker_cannot_publish(self):
        missing=dict(self.fixture.runner)
        del missing["version"]
        invalid=[missing,dict(self.fixture.runner,schema="unknown"),
                 dict(self.fixture.runner,extra=True)]
        invalid += [dict(self.fixture.runner,version=v) for v in (0,1,3,True,"2",None)]
        for runner in invalid:
            with self.subTest(version=runner.get("version")),self.assertRaisesRegex(ValidationError,"result_schema"):
                receipt_lines(runner,self.fixture.batch,self.fixture.head)
        for mode in ("offline_mock", "academic_offline_rehearsal", "academic_live"):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValidationError, "result_mock_only"):
                receipt_lines(dict(self.fixture.runner, mode=mode), self.fixture.batch, self.fixture.head)
        lines=receipt_lines(self.fixture.runner,self.fixture.batch,self.fixture.head)
        old="\n".join(line.replace("AUDITOR-LIVE-RECEIPT","YGG046-LIVE-RECEIPT") for line in lines)
        with self.assertRaisesRegex(ValidationError,"live_log_chunks"):
            attach_observed_receipt(old,batch=self.fixture.batch,claim_commit=self.fixture.head,
                observation=self.fixture.final_observation)

    def test_retired_pilot_workflow_boundary(self):
        # The completed pilot is historical; the active tree must not
        # reinstall its one-shot launch configuration or activation file.
        root=Path(__file__).resolve().parents[5]
        self.assertFalse((root/".github/workflows/ygg046-academic-pilot.yml").exists())
        self.assertFalse((root/"pipeline/.academic-activation.json").exists())
