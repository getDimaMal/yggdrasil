"""Read-only Actions handoff probe. Public fixture, not a credential or claim.

The trusted external operator publishes one child commit with a fixture
bound to the observed run. Never use this module to authorize inference.
"""
import json
import os
from pathlib import Path
import time

from auditor.adapters import ValidationError
from auditor.execution import BRANCH
from auditor.store import GitReservationStore, GENESIS
from auditor.ledger import HEX, require
from auditor.runtime import git, verify_context, MAX_EVENT_BYTES

ACTIVATE = "YGG-046 verify read-only runner handoff"
PUBLISH = "YGG-046 publish synthetic runner handoff"
FILE = "pipeline/.runner-handoff.json"
SCHEMA = "yggdrasil-handoff-probe-v1"
JOB = "verify"
FIELDS = {"schema","mode","activation_sha","run_id","run_attempt","job"}

def verify_handoff(context, job, record, *, tip, parents, message, changes):
    require(job == JOB and isinstance(record,dict) and set(record) == FIELDS,
            "handoff_schema")
    require(isinstance(tip,str) and HEX.fullmatch(tip)
            and tip != context["revision"] and parents == [context["revision"]]
            and message == PUBLISH and changes == ["A\t"+FILE], "handoff_commit")
    require(record == {"schema":SCHEMA,"mode":"synthetic_read_only",
            "activation_sha":context["revision"],"run_id":context["run_id"],
            "run_attempt":1,"job":JOB}
            and type(record["run_attempt"]) is int, "handoff_binding")
    return {"run_id":context["run_id"],"activation_sha":context["revision"],
            "handoff_commit":tip,"job":job,"mode":"synthetic_read_only",
            "inference_calls":0,"journal_writes":0,"execution_authorized":False}

def main():
    path = Path(os.environ["GITHUB_EVENT_PATH"])
    require(path.is_file() and path.stat().st_size <= MAX_EVENT_BYTES,"runtime_event_file")
    lineage = git("rev-list","--parents","-n","1","HEAD").split()
    context = verify_context(os.environ,json.loads(path.read_bytes()),
        head=lineage[0],parents=lineage[1:],message=git("show","-s","--format=%B","HEAD"),
        expected_message=ACTIVATE)
    job = os.environ.get("GITHUB_JOB")
    require(job == JOB and not git("status","--porcelain"),"handoff_context")
    store = GitReservationStore()
    require(store.read() == (GENESIS,{"schema":"yggdrasil-cross-run-reservations-v1","batches":[]}),
            "handoff_journal")
    # Read only the protected branch tip, never checkout or execute its contents.
    # A timeout or unrelated child fails closed. No retries of an API request.
    deadline = time.monotonic()+150
    while time.monotonic() < deadline:
        git("fetch","--no-tags","--depth=2","origin",BRANCH)
        tip = git("rev-parse","FETCH_HEAD")
        if tip == context["revision"]:
            time.sleep(3)
            continue
        parents = git("rev-list","--parents","-n","1",tip).split()[1:]
        changes = git("diff-tree","--no-commit-id","--name-status","-r",
                      context["revision"],tip).splitlines()
        require(changes == ["A\t"+FILE],"handoff_commit")
        raw = git("show",tip+":"+FILE)
        require(len(raw) <= 2048,"handoff_size")
        result = verify_handoff(context,job,json.loads(raw),tip=tip,parents=parents,
            message=git("show","-s","--format=%B",tip),changes=changes)
        require(store.read()[0] == GENESIS,"handoff_journal")
        print(json.dumps(result,sort_keys=True))
        return
    raise ValidationError("handoff_timeout")

if __name__ == "__main__":
    try:
        main()
    except (ValidationError,ValueError,KeyError,TypeError,AttributeError,OSError,IndexError):
        raise SystemExit("auditor_handoff_probe_failed") from None
