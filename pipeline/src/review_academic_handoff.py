"""Read-only academic runner/controller handshake; never an inference grant.

A protected branch child commit conveys independently observed Actions run
metadata. The runner verifies the exact parent, tree delta, and context.
No credentials, provider requests, production writes, or executable payload.
"""
import json
import os
from pathlib import Path
import time

from review_academic_gate import WORKFLOW, JOB
from review_academic_plan import EVIDENCE_BLOB, load_frozen_preparation
from review_adapters import ValidationError, encode, digest
from review_execution import BRANCH
from review_git_store import GitReservationStore, GENESIS
from review_ledger import require, HEX
from review_runtime import git, verify_context, MAX_EVENT_BYTES

ACTIVATE = "YGG-046 activate read-only academic runner handoff"
PUBLISH = "YGG-046 publish observed academic runner handoff"
ACTIVATION = "pipeline/.academic-handoff-activation.json"
HANDOFF = "pipeline/.academic-handoff-observed.json"
SCHEMA = "yggdrasil-academic-runner-handoff-v1"

def activation_record(parent):
    require(isinstance(parent,str) and HEX.fullmatch(parent),"academic_handoff_parent")
    return {"schema":SCHEMA,"mode":"read_only_probe","reviewed_revision":parent,
            "evidence_blob":EVIDENCE_BLOB,"execution_authorized":False}

def verify_observation(context, record, *, tip, parents, message, changes):
    require(isinstance(tip,str) and HEX.fullmatch(tip) and tip!=context["revision"]
            and parents==[context["revision"]] and message==PUBLISH
            and changes==["A\t"+HANDOFF],"academic_handoff_commit")
    require(isinstance(record,dict),"academic_handoff_record")
    job_id=record.get("job_id")
    require(isinstance(job_id,str) and job_id.isascii() and job_id.isdigit()
            and 0<len(job_id)<=24 and job_id[0]!="0","academic_handoff_job_id")
    expected={"schema":SCHEMA,"mode":"read_only_probe","activation_sha":context["revision"],
              "reviewed_revision":context["parent_revision"],"run_id":context["run_id"],
              "run_attempt":1,"job":JOB,"job_id":job_id,"evidence_blob":EVIDENCE_BLOB,
              "execution_authorized":False}
    require(encode(record)==encode(expected),"academic_handoff_record")
    return {"mode":"real_runner_read_only_handoff","run_id":context["run_id"],
            "job_id":job_id,"activation_sha":context["revision"],
            "reviewed_revision":context["parent_revision"],"handoff_commit":tip,
            "record_sha256":digest(encode(record)),"first_attempt":True,
            "journal_head":GENESIS,"provider_calls":0,"production_journal_writes":0,
            "canonical_changes":0,"execution_authorized":False}

def main():
    path=Path(os.environ["GITHUB_EVENT_PATH"])
    require(path.is_file() and path.stat().st_size<=MAX_EVENT_BYTES,"runtime_event_file")
    lineage=git("rev-list","--parents","-n","1","HEAD").split()
    context=verify_context(os.environ,json.loads(path.read_bytes()),
        head=lineage[0],parents=lineage[1:],message=git("show","-s","--format=%B","HEAD"),
        expected_message=ACTIVATE,expected_workflow=WORKFLOW)
    require(os.environ.get("GITHUB_JOB")==JOB and not git("status","--porcelain"),
            "academic_handoff_context")
    changes=git("diff-tree","--no-commit-id","--name-status","-r",
                context["parent_revision"],context["revision"]).splitlines()
    require(changes==["A\t"+ACTIVATION],"academic_handoff_activation_tree")
    raw=Path(ACTIVATION).read_bytes()
    require(len(raw)<=2048 and encode(json.loads(raw))==encode(activation_record(context["parent_revision"])),
            "academic_handoff_activation")
    report=load_frozen_preparation()
    require(report["allocated_requests"]==8,"academic_handoff_evidence")
    store=GitReservationStore()
    empty={"schema":"yggdrasil-cross-run-reservations-v1","batches":[]}
    require(store.read()==(GENESIS,empty),"academic_handoff_production_journal")
    print(json.dumps({"mode":"awaiting_controller_observation","run_id":context["run_id"],
        "activation_sha":context["revision"],"execution_authorized":False},sort_keys=True),flush=True)
    deadline=time.monotonic()+150
    while time.monotonic()<deadline:
        git("fetch","--no-tags","--depth=2","origin",BRANCH)
        tip=git("rev-parse","FETCH_HEAD")
        if tip==context["revision"]:
            time.sleep(3)
            continue
        parents=git("rev-list","--parents","-n","1",tip).split()[1:]
        changes=git("diff-tree","--no-commit-id","--name-status","-r",
                    context["revision"],tip).splitlines()
        require(changes==["A\t"+HANDOFF],"academic_handoff_commit")
        raw=git("show",tip+":"+HANDOFF)
        require(len(raw)<=2048,"academic_handoff_size")
        result=verify_observation(context,json.loads(raw),tip=tip,parents=parents,
            message=git("show","-s","--format=%B",tip),changes=changes)
        require(store.read()==(GENESIS,empty),"academic_handoff_production_journal")
        print(json.dumps(result,sort_keys=True))
        return
    raise ValidationError("academic_handoff_timeout")

if __name__=="__main__":
    try:
        main()
    except (ValidationError,ValueError,KeyError,TypeError,AttributeError,OSError,IndexError):
        raise SystemExit("academic_runner_handoff_failed") from None
