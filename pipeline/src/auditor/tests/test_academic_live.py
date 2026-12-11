from copy import deepcopy
from pathlib import Path
import unittest
from auditor.tests.support.deployment import WORKFLOW, JOB, observe_workflow, attach_observed_receipt, candidate_publication, pilot_store
from auditor.tests.support.experiment import receipt_lines, validate_live_bundle
from auditor.models.contracts import ValidationError
from auditor.models.integrity import digest, encode
from auditor.tests.support.academic_live import AcademicLiveFixture

class AcademicLiveTests(unittest.TestCase):
    def setUp(self):
        self.fixture = AcademicLiveFixture()

    def test_authenticated_delivery_format_and_pointer(self):
        bundle=self.fixture.observed()
        self.assertEqual((bundle["schema"], bundle["version"]), ("execution-results", 1))
        self.assertTrue(all(line.startswith("AUDITOR-LIVE-RECEIPT ")
            for line in receipt_lines(self.fixture.runner,self.fixture.batch,self.fixture.head)))
        totals=validate_live_bundle(bundle,self.fixture.batch,self.fixture.head)
        self.assertEqual((totals["provisional"],totals["not_run"]),(2,6))
        state,pointer=candidate_publication(self.fixture.claimed,self.fixture.head,bundle,
            now="2026-01-01T00:10:00+00:00")
        self.assertEqual(state["batches"][-1]["result"],pointer)
        self.assertEqual(pointer["bundle_sha256"],digest(encode(bundle)))
        self.assertEqual(pilot_store()._validate_result(bundle,self.fixture.batch,self.fixture.head),totals)
    def test_reject_untrusted_receipt_modes_and_spacing(self):
        for mode in ("academic_offline_rehearsal","offline_mock"):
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

    def test_legacy_receipt_is_verifiable_but_not_publishable(self):
        state=deepcopy(self.fixture.claimed)
        batch=state["batches"][-1]
        del batch["claim"]["observation"]
        runner=dict(self.fixture.runner, schema="yggdrasil-academic-live-results-v1")
        del runner["version"]
        bundle={**runner,"origin":{"run_id":"123","job_id":"456",
            "workflow":WORKFLOW,"job":JOB,"run_attempt":1,
            "receipt_sha256":digest(encode(runner))}}
        before=encode(bundle)
        self.assertEqual(pilot_store()._validate_result(bundle,batch,self.fixture.head)["provisional"],2)
        self.assertEqual(encode(bundle),before)
        with self.assertRaisesRegex(ValidationError,"controller_observation"):
            validate_live_bundle(bundle,batch,self.fixture.head)
        # Current results may not claim the old, unobserved provenance shape.
        current={**self.fixture.runner,"origin":dict(bundle["origin"],
            receipt_sha256=digest(encode(self.fixture.runner)))}
        with self.assertRaisesRegex(ValidationError,"controller_observation"):
            pilot_store()._validate_result(current,batch,self.fixture.head)
        with self.assertRaisesRegex(ValidationError,"controller_observation"):
            candidate_publication(state,self.fixture.head,bundle,now="2026-01-01T00:10:00+00:00")
        with self.assertRaisesRegex(ValidationError,"controller_observation"):
            self.fixture.check_claim_readback(after=(self.fixture.head,state))

    def test_legacy_observed_result_is_read_only_even_with_current_observation(self):
        original=self.fixture.observed()
        runner={k:v for k,v in original.items() if k not in ("origin","version")}
        runner["schema"]="yggdrasil-academic-live-results-v1"
        legacy={**runner,"origin":dict(original["origin"],receipt_sha256=digest(encode(runner)))}
        before=encode(legacy)
        self.assertEqual(pilot_store()._validate_result(legacy,self.fixture.batch,self.fixture.head)["provisional"],2)
        self.assertEqual(encode(legacy),before)
        with self.assertRaisesRegex(ValidationError,"result_schema"):
            candidate_publication(self.fixture.claimed,self.fixture.head,legacy,
                                  now="2026-01-01T00:10:00+00:00")
        with self.assertRaisesRegex(ValidationError,"result_schema"):
            receipt_lines(runner,self.fixture.batch,self.fixture.head)
        from auditor.adapters.github import encode_receipt_lines
        with self.assertRaisesRegex(ValidationError,"result_schema"):
            attach_observed_receipt("\n".join(encode_receipt_lines(runner)),
                batch=self.fixture.batch,claim_commit=self.fixture.head,
                observation=self.fixture.final_observation)
        legacy["origin"]["receipt_sha256"]=original["origin"]["receipt_sha256"]
        with self.assertRaisesRegex(ValidationError,"live_result_origin"):
            pilot_store()._validate_result(legacy,self.fixture.batch,self.fixture.head)

    def test_current_schema_is_strict_and_old_marker_cannot_publish(self):
        missing=dict(self.fixture.runner)
        del missing["version"]
        invalid=[missing,dict(self.fixture.runner,schema="unknown"),
                 dict(self.fixture.runner,extra=True)]
        invalid += [dict(self.fixture.runner,version=v) for v in (0,2,True,"1",None)]
        for runner in invalid:
            with self.subTest(version=runner.get("version")),self.assertRaisesRegex(ValidationError,"result_schema"):
                receipt_lines(runner,self.fixture.batch,self.fixture.head)
        lines=receipt_lines(self.fixture.runner,self.fixture.batch,self.fixture.head)
        old="\n".join(line.replace("AUDITOR-LIVE-RECEIPT","YGG046-LIVE-RECEIPT") for line in lines)
        with self.assertRaisesRegex(ValidationError,"live_log_chunks"):
            attach_observed_receipt(old,batch=self.fixture.batch,claim_commit=self.fixture.head,
                observation=self.fixture.final_observation)

    def test_retired_pilot_workflow_boundary(self):
        # The completed pilot is historical; the active tree must not
        # reinstall its one-shot launch configuration or activation file.
        root=Path(__file__).resolve().parents[4]
        self.assertFalse((root/".github/workflows/ygg046-academic-pilot.yml").exists())
        self.assertFalse((root/"pipeline/.academic-activation.json").exists())
        # Preserve the exact historical workflow identity: old receipts
        # must remain verifiable even after the executable YAML is removed.
        from auditor.tests.support.deployment import WORKFLOW, JOB
        self.assertEqual(WORKFLOW,
            "getDimaMal/yggdrasil/.github/workflows/ygg046-academic-pilot.yml"
            "@refs/heads/feature/ai-auditor/ygg-046-multi-agent-validation")
        self.assertEqual(JOB,"academic_pilot")
