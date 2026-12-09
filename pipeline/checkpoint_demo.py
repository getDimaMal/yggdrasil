"""Cross-runner checkpoint demonstration: mock completions only."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from attempt_journal import QueueError, digest
from git_checkpoint import GitCheckpoint

def params(run, suffix):
    task = "synthetic-checkpoint:"+run+":"+suffix
    return dict(task_id=task,source_sha256="synthetic-only",protocol="checkpoint-demo-v1",
                provider="mock",model="mock",request_sha256=digest({"task":task}),
                token_reservation=100,now=datetime.now(timezone.utc),
                max_daily_calls=1000,max_daily_tokens=1000000,
                max_minute_calls=100,max_minute_tokens=10000)

def require_duplicate(journal, parameters, state):
    try:
        journal.reserve(**parameters)
    except QueueError as exc:
        if str(exc) != "already_recorded_"+state:
            raise RuntimeError("unexpected_duplicate_state") from None
    else:
        raise RuntimeError("duplicate_reservation_accepted")

def run(stage, root, remote, run_id):
    if not re.fullmatch(r"\d{1,24}",run_id):
        raise ValueError("invalid_run_id")
    cp=GitCheckpoint(root,remote,allow_initialize=(stage=="reserve"))
    a,b=params(run_id,"complete"),params(run_id,"interrupted")
    try:
        if stage=="reserve":
            cp.journal.reserve(**a)
            cp.journal.reserve(**b)
            head=cp.publish("Reserve synthetic tasks for "+run_id)
            return {"stage":stage,"state_commit":head,"durable_leases":2}
        records={r["task_id"]:r for r in cp.journal.snapshot()["attempts"]}
        ra,rb=records[a["task_id"]],records[b["task_id"]]
        if stage=="recover":
            require_duplicate(cp.journal,a,"leased")
            require_duplicate(cp.journal,b,"leased")
            cp.journal.finish(ra["attempt_id"],state="provisional",
                now=datetime.now(timezone.utc),result={"relation":"equivalent","mock":True},
                actual_tokens=80)
            cp.journal.finish(rb["attempt_id"],state="unknown_outcome",
                now=datetime.now(timezone.utc),error_code="simulated_interruption")
            head=cp.publish("Record synthetic recovery for "+run_id)
            return {"stage":stage,"state_commit":head,"recovered_leases":2,
                    "mock_results":1,"unknown_outcomes":1}
        if stage=="verify":
            require_duplicate(cp.journal,a,"provisional")
            require_duplicate(cp.journal,b,"unknown_outcome")
            changed=dict(b,request_sha256=digest({"changed":True}))
            try:
                cp.journal.reserve(**changed)
            except QueueError as exc:
                if str(exc)!="unresolved_previous_attempt":
                    raise RuntimeError("unexpected_changed_request_state") from None
            else:
                raise RuntimeError("unknown_outcome_replayed")
            if ra["result"] != {"relation":"equivalent","mock":True} or ra["actual_tokens"] != 80:
                raise RuntimeError("result_not_restored")
            return {"stage":stage,"restored_results":1,"held_unknown_outcomes":1,
                    "duplicates_blocked":3,"provider_calls":0,"main_graph_modified":False}
        raise ValueError("invalid_stage")
    finally:
        cp.close()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stage",choices=("reserve","recover","verify"),required=True)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--remote",required=True)
    p.add_argument("--run-id",required=True)
    a=p.parse_args()
    print(json.dumps(run(a.stage,a.root,a.remote,a.run_id),sort_keys=True))

if __name__=="__main__":
    main()
