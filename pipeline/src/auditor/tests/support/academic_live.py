"""Shared offline academic approval, claim and observed receipt fixtures."""
from auditor.tests.support.deployment import (SCHEMA as APPROVAL_SCHEMA, plan_from_approval,
    REPOSITORY, BRANCH, WORKFLOW, WORKFLOW_ID, WORKFLOW_NAME, JOB_NAME,
    observe_workflow, attach_observed_receipt, verify_claim_readback)
from auditor.tests.support.experiment import frozen_receipt_views
from auditor.tests.support.experiment import receipt_lines
from auditor.models.receipts import result_envelope
from auditor.models.integrity import digest, encode
from auditor.models.reservation import initial
from auditor.tests.support.experiment import append_validated_plan, claim_batch

class AcademicLiveFixture:
    def __init__(self):
        self.approval={"schema":APPROVAL_SCHEMA,"version":1,"activation_id":"unit-test-only",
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
        self.runner=result_envelope({"mode":"academic_live","binding":{**self.binding,
            "claim_commit":self.head},"records":records,"ledger":rows,"canonical_changes":0})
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

    def observed(self,runner=None):
        lines=receipt_lines(self.runner if runner is None else runner,self.batch,self.head)
        logs="\n".join("2026-01-01T00:10:00.000Z "+line for line in lines)
        return attach_observed_receipt(logs,batch=self.batch,claim_commit=self.head,
            observation=self.final_observation)

    def check_claim_readback(self, **changes):
        args=dict(before=(self.binding["reservation_commit"],self.reserved),
                  after=(self.head,self.claimed),binding=self.binding,
                  nonce="d"*64,now="2026-01-01T00:02:01+00:00",observed_required=True)
        return verify_claim_readback(**{**args,**changes})

