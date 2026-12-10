from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import unittest

from auditor.tests.support.deployment import (SCHEMA as APPROVAL_SCHEMA, plan_from_approval,
    REPOSITORY, BRANCH, WORKFLOW, WORKFLOW_ID, WORKFLOW_NAME, JOB, JOB_NAME,
    observe_workflow)
from auditor.protocols.wa_va_multi_agent_v1 import frozen_receipt_views
from auditor.services.publication import LIVE_SCHEMA as SCHEMA, receipt_lines, validate_live_bundle
from auditor.tests.support.deployment import attach_observed_receipt, candidate_publication, IDENTITY, STORAGE
from auditor.models.context import ExecutionContext
from auditor.models.contracts import ValidationError
from auditor.models.integrity import digest, encode
from auditor.models.reservation import initial
from auditor.services.planning import append_validated_plan, claim_batch
from auditor.services.authorization import activation_message
from auditor.storages.store import GitReservationStore
from auditor.controllers.owner import OwnerController
from auditor.services.owner import PILOT_STORE_CHECKS, pilot_store as configured_store
from auditor.tests.support.deployment import pilot_store

class AcademicLiveTests(unittest.TestCase):
    def setUp(self):
        self.approval={"schema":APPROVAL_SCHEMA,"activation_id":"unit-test-only",
            "revision":"a"*64,"approved_at":"2026-01-01T00:00:00+00:00",
            "expires_at":"2026-01-01T01:00:00+00:00","owner":"getDimaMal",
            "rights_ref":"test-rights","account_ref":"test-account","environment_ref":"test-env",
            "paid_budget":0,"requests":8,"reserved_tokens":43362,"minute_tokens":8000,
            "daily_tokens_available":43362,"daily_requests_available":8,
            "exclusive_account_window":True,"public_subset_only":True,"publish_normalized_results":True}
        self.now="2026-01-01T00:01:00+00:00"
        self.plan=plan_from_approval(self.approval,now=self.now)
        self.reserved=append_validated_plan(initial(),self.plan,now=self.now)
        self.binding={"run_id":"123","activation_sha":"b"*64,"reservation_commit":"c"*64,
                      "plan_sha256":digest(encode(self.plan))}
        self.run,self.job=self.workflow_records()
        observation=observe_workflow(self.run,self.job,run_id=self.binding["run_id"],
            activation_sha=self.binding["activation_sha"],phase="claim")
        self.claimed=claim_batch(self.reserved,binding=self.binding,nonce="d"*64,
            now="2026-01-01T00:02:00+00:00",observation=observation)
        self.final_run,self.final_job=self.workflow_records(completed=True)
        self.final_observation=observe_workflow(self.final_run,self.final_job,
            run_id=self.binding["run_id"],activation_sha=self.binding["activation_sha"],
            phase="finalize")
        self.batch=self.claimed["batches"][-1]
        self.head="e"*64
        views,_=frozen_receipt_views()
        records=[]
        rows=[]
        for n,a in enumerate(self.plan["attempts"]):
            i=a["identity"]
            rec={"identity":i,"status":"not_run"}
            row={"request_sha256":i["request_sha256"],"provider":"groq",
                 "reserved_tokens":a["reserved_tokens"],"status":"pending",
                 "reserved_at":None,"finished_at":None,"receipt":None}
            if n<2:
                usage={"prompt_tokens":10,"completion_tokens":20,"total_tokens":30}
                p=views[i["request_sha256"]]
                rec.update(status="provisional",decision={"relation":"equivalent",
                    "grade_comparison":"same_or_overlapping","rationale":"Unit test data only.",
                    "wa_components":["test"],"va_components":["test"],"evidence_ids":list(p.primary_ids)},
                    usage=usage,response_sha256="f"*64)
                row.update(status="finished",reserved_at=["2026-01-01T00:03:00+00:00","2026-01-01T00:04:03+00:00"][n],
                    finished_at=["2026-01-01T00:03:02+00:00","2026-01-01T00:04:05+00:00"][n],
                    receipt={"status":"provisional","usage":usage,"response_sha256":"f"*64,
                             "reservation_exceeded":False})
            records.append(rec)
            rows.append(row)
        self.runner={"schema":SCHEMA,"mode":"academic_live","binding":{**self.binding,
            "claim_commit":self.head},"records":records,"ledger":rows,"canonical_changes":0}
    def workflow_records(self, *, completed=False):
        # Synthetic GitHub REST records only; no network or production job.
        status,conclusion=("completed","success") if completed else ("in_progress",None)
        api="https://api.github.com/repos/"+REPOSITORY+"/actions/"
        common={"head_branch":BRANCH.removeprefix("refs/heads/"),
            "head_sha":self.binding["activation_sha"],"run_attempt":1,
            "status":status,"conclusion":conclusion}
        run={**common,"id":123,"repository":{"full_name":REPOSITORY},
            "head_repository":{"full_name":REPOSITORY},"event":"push",
            "path":WORKFLOW.split("/",2)[2].split("@",1)[0],
            "workflow_id":WORKFLOW_ID,"name":WORKFLOW_NAME}
        job={**common,"id":456,"run_id":123,"run_url":api+"runs/123",
            "url":api+"jobs/456","name":JOB_NAME,"workflow_name":WORKFLOW_NAME}
        return run,job

    def test_approval_rejects_missing_rights_and_budget(self):
        for k,v in (("rights_ref","not-authorized"),("paid_budget",1),("daily_tokens_available",43361),
                    ("daily_requests_available",7),("exclusive_account_window",False),
                    ("publish_normalized_results",False),("public_subset_only",False)):
            with self.subTest(k=k),self.assertRaises(ValidationError):
                plan_from_approval(dict(self.approval,**{k:v}),now=self.now)
        with self.assertRaises(ValidationError):
            plan_from_approval(self.approval,now="2026-01-01T01:00:00+00:00")
        self.assertEqual(self.plan["approval_ref"],"owner-approval-"+digest(encode(self.approval)))
    def observed(self,runner=None):
        lines=receipt_lines(self.runner if runner is None else runner,self.batch,self.head)
        logs="\n".join("2026-01-01T00:10:00.000Z "+line for line in lines)
        return attach_observed_receipt(logs,batch=self.batch,claim_commit=self.head,
            observation=self.final_observation)
    def test_authenticated_delivery_format_and_pointer(self):
        bundle=self.observed()
        totals=validate_live_bundle(bundle,self.batch,self.head)
        self.assertEqual((totals["provisional"],totals["not_run"]),(2,6))
        state,pointer=candidate_publication(self.claimed,self.head,bundle,
            now="2026-01-01T00:10:00+00:00")
        self.assertEqual(state["batches"][-1]["result"],pointer)
        self.assertEqual(pointer["bundle_sha256"],digest(encode(bundle)))
        self.assertEqual(pilot_store()._validate_result(bundle,self.batch,self.head),totals)
    def test_reject_untrusted_receipt_modes_and_spacing(self):
        for mode in ("academic_offline_rehearsal","offline_mock"):
            with self.assertRaises(ValidationError):
                self.observed(dict(self.runner,mode=mode))
        altered=deepcopy(self.runner)
        altered["ledger"][1]["reserved_at"]="2026-01-01T00:04:02+00:00"
        with self.assertRaisesRegex(ValidationError,"result_live_spacing"):
            self.observed(altered)
        altered=deepcopy(self.runner)
        altered["records"][0]["decision"]["rationale"]="OFFLINE FIXTURE ONLY"
        with self.assertRaisesRegex(ValidationError,"result_fixture_marker"):
            self.observed(altered)
    def test_live_completion_must_precede_approval_expiry(self):
        # The final attempted request may start within the window but finish
        # at or after its expiry. Neither case may be published as live.
        for finished_at in ("2026-01-01T01:00:00+00:00",
                            "2026-01-01T01:00:00.000001+00:00"):
            with self.subTest(finished_at=finished_at):
                altered=deepcopy(self.runner)
                altered["ledger"][1]["finished_at"]=finished_at
                with self.assertRaisesRegex(ValidationError,"result_live_expiry"):
                    self.observed(altered)
                # Unknown outcomes must not bypass the deadline either.
                altered["records"][1]={"identity":altered["records"][1]["identity"],
                    "status":"transport_unknown_outcome"}
                altered["ledger"][1].update(status="unknown",receipt={
                    "status":"transport_unknown_outcome","usage":None,
                    "response_sha256":None,"reservation_exceeded":False})
                with self.assertRaisesRegex(ValidationError,"result_live_expiry"):
                    self.observed(altered)
        valid=deepcopy(self.runner)
        valid["ledger"][1]["finished_at"]="2026-01-01T00:59:59.999999+00:00"
        self.assertEqual(validate_live_bundle(self.observed(valid),self.batch,self.head)["provisional"],2)
    def test_reject_missing_or_duplicate_log_chunks(self):
        lines=receipt_lines(self.runner,self.batch,self.head)
        for rows in (lines[:-1],lines+lines,lines[::-1]):
            with self.assertRaises(ValidationError):
                attach_observed_receipt("\n".join(rows),batch=self.batch,claim_commit=self.head,
                    observation=self.final_observation)
        bundle=self.observed()
        bundle["origin"]["run_id"]="124"
        with self.assertRaises(ValidationError):
            validate_live_bundle(bundle,self.batch,self.head)
    def check_claim_readback(self, **changes):
        from auditor.tests.support.deployment import verify_claim_readback
        args=dict(before=(self.binding["reservation_commit"],self.reserved),
                  after=(self.head,self.claimed),binding=self.binding,
                  nonce="d"*64,now="2026-01-01T00:02:01+00:00",observed_required=True)
        return verify_claim_readback(**{**args,**changes})

    def test_verified_claim_readback_is_not_execution_authority(self):
        result=self.check_claim_readback()
        self.assertIs(result["execution_authorized"],False)
        self.assertEqual(result["claim_commit"],self.head)
        self.assertEqual(result["state_sha256"],digest(encode(self.claimed)))

    def test_claim_readback_rejects_mismatched_run_or_activation(self):
        for key,value in (("run_id","124"),("activation_sha","f"*64),
                          ("plan_sha256","f"*64),("reservation_commit","f"*64)):
            with self.subTest(field=key),self.assertRaises(ValidationError):
                self.check_claim_readback(binding=dict(self.binding,**{key:value}))

    def test_claim_readback_rejects_wrong_nonce_and_head(self):
        with self.assertRaises(ValidationError):
            self.check_claim_readback(nonce="f"*64)
        with self.assertRaises(ValidationError):
            self.check_claim_readback(after=(self.binding["reservation_commit"],self.claimed))

    def test_claim_readback_rejects_changed_transition(self):
        altered=deepcopy(self.claimed)
        altered["batches"][0]["rights_ref"]="forged-rights"
        with self.assertRaises(ValidationError):
            self.check_claim_readback(after=(self.head,altered))
        with self.assertRaises(ValidationError):
            self.check_claim_readback(after=(self.head,self.reserved))

    def test_claim_readback_rejects_expired_or_future_claim(self):
        for now in ("2026-01-01T01:00:00+00:00","2026-01-01T00:01:59+00:00"):
            with self.subTest(now=now),self.assertRaises(ValidationError):
                self.check_claim_readback(now=now)

    def test_claim_cannot_be_consumed_twice(self):
        from auditor.services.authorization import candidate_claim
        with self.assertRaises(ValidationError):
            candidate_claim(self.claimed,binding=self.binding,nonce="f"*64,
                            now="2026-01-01T00:02:01+00:00")

    def test_live_receipt_rejects_untrusted_origin_fields(self):
        for key,value in (("workflow","other"),("job","verify"),
                          ("run_attempt",2),("run_attempt",True),("job_id","0"),
                          ("receipt_sha256","f"*64),("execution_authorized",True)):
            bundle=self.observed()
            bundle["origin"][key]=value
            with self.subTest(field=key,value=value),self.assertRaises(ValidationError):
                validate_live_bundle(bundle,self.batch,self.head)

    def test_observed_metadata_must_match_workflow_and_job(self):
        for target,key,value in (
            ("run","workflow_id",1),("run","run_attempt",2),
            ("run","head_sha","f"*64),("run","event","pull_request"),
            ("run","head_repository",{"full_name":"other/repo"}),
            ("job","name","verify"),("job","run_id",124),
            ("job","url","https://invalid.example/jobs/456"),
            ("job","status","completed")):
            run,job=deepcopy(self.run),deepcopy(self.job)
            (run if target=="run" else job)[key]=value
            with self.subTest(target=target,key=key),self.assertRaises(ValidationError):
                observe_workflow(run,job,run_id=self.binding["run_id"],
                    activation_sha=self.binding["activation_sha"],phase="claim")

    def test_receipt_cannot_switch_jobs_after_claim(self):
        job=dict(self.final_job,id=457,url=self.final_job["url"].replace("/456","/457"))
        other=observe_workflow(self.final_run,job,run_id=self.binding["run_id"],
            activation_sha=self.binding["activation_sha"],phase="finalize")
        with self.assertRaisesRegex(ValidationError,"controller_observed_job_changed"):
            attach_observed_receipt("\n".join(receipt_lines(self.runner,self.batch,self.head)),
                batch=self.batch,claim_commit=self.head,observation=other)

    def test_legacy_receipt_is_verifiable_but_not_publishable(self):
        state=deepcopy(self.claimed)
        batch=state["batches"][-1]
        del batch["claim"]["observation"]
        bundle={**self.runner,"origin":{"run_id":"123","job_id":"456",
            "workflow":WORKFLOW,"job":JOB,"run_attempt":1,
            "receipt_sha256":digest(encode(self.runner))}}
        self.assertEqual(validate_live_bundle(bundle,batch,self.head)["provisional"],2)
        with self.assertRaisesRegex(ValidationError,"controller_observation"):
            candidate_publication(state,self.head,bundle,now="2026-01-01T00:10:00+00:00")
        with self.assertRaisesRegex(ValidationError,"controller_observation"):
            self.check_claim_readback(after=(self.head,state))

    def test_owner_controller_requires_reviewed_store_policy(self):
        context=ExecutionContext(IDENTITY,STORAGE,"a"*64)
        store = configured_store(configuration=STORAGE,context=context)
        self.assertIs(OwnerController(store,context=context).store, store)
        modified = replace(store.checks, gate=lambda *args, **kwargs: {})
        with self.assertRaisesRegex(ValidationError, "controller_store"):
            OwnerController(GitReservationStore(checks=modified,configuration=STORAGE),context=context)

    def test_controller_and_runner_import_without_io(self):
        # Both trust-boundary modules must remain importable after refactoring.
        import importlib
        from unittest.mock import patch
        with patch("subprocess.run", side_effect=AssertionError("unexpected subprocess")):
            controller=importlib.import_module("auditor.controllers.owner")
            runner=importlib.import_module("auditor.controllers.runner")
        self.assertTrue(callable(controller.OwnerController))
        self.assertTrue(callable(runner.main))
        service=importlib.import_module("auditor.services.runner")
        self.assertTrue(callable(service.wait_for_claim))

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
