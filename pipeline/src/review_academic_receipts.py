"""Read-only exact academic receipt validation from pinned public metadata.

This is deliberately a metadata view, not a Prepared request or execution
authority. It cannot reconstruct or send prompts. Offline receipts remain
explicitly distinct from the live receipts checked by the production wrapper.
"""
from dataclasses import dataclass
from review_academic_plan import load_frozen_preparation
from review_adapters import PROTOCOL, SOURCE_SHA, TASK_SHA, GROQ_PILOT, baseline, frozen_tasks
from review_ledger import require
from review_results import _validate_bundle

@dataclass(frozen=True)
class ReceiptIdentity:
    identity: dict
    provider: object
    primary_ids: tuple
    evidence_ids: tuple

def frozen_receipt_views():
    tasks={t["task_id"]:t for t in frozen_tasks()}
    protocol_hash=baseline()[1]
    views={}
    attempts=[]
    for row in load_frozen_preparation()["new_requests"]:
        p=GROQ_PILOT[row["validator"]]
        task=tasks[row["task_id"]]
        primary=tuple(task[s]["node"]["id"] for s in ("washington","virginia"))
        ids=set(primary)
        for s in ("washington","virginia"):
            ids.update(n["id"] for level in task[s]["ancestors_by_distance"] for n in level)
        identity={"protocol":PROTOCOL,"baseline_protocol_sha256":protocol_hash,
            "scope":"frozen_wa_va","task_id":row["task_id"],"source_sha256":SOURCE_SHA,
            "tasks_sha256":TASK_SHA,"payload_sha256":row["payload_sha256"],
            "validator_id":p.validator_id,"provider":p.name,"model":p.model,
            "request_sha256":row["request_sha256"]}
        views[row["request_sha256"]]=ReceiptIdentity(identity,p,primary,tuple(sorted(ids)))
        attempts.append({"identity":identity,"reserved_tokens":row["reserved_tokens"]})
    return views,sorted(attempts,key=lambda a:a["identity"]["request_sha256"])

def validate_frozen_offline_bundle(bundle,batch,claim_commit):
    views,expected=frozen_receipt_views()
    require(batch["attempts"]==expected,"academic_result_frozen_set")
    return _validate_bundle(bundle,batch,claim_commit,academic_prepared=views)
