"""Mock-only queue control pilot. The history is append-only.

Pause/resume controls ordinary operation, not previously submitted tasks.
Reconciliation abandons a held attempt without deleting or retrying it.
Quota acknowledgement is synthetic-only and bound to the exact latest result.
"""
import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from attempt_journal import Journal, QueueError, digest, canonical, timestamp
from git_checkpoint import CheckpointError
from synthetic_queue import (
    QueueCheckpoint, MockProvider, execute, summarize, MAX_BATCH, MANIFEST_SHA,
)

CONTROL_PROTOCOL="queue-control-v1"
STATE_REF="refs/heads/state/auditor-queue-control-mock-v1"
REASONS={"operator_pause","operator_resume","mock_quota_verified",
         "mock_outcome_abandoned"}
ACTIONS={"pause":"operator_pause","resume":"operator_resume",
         "ack_quota":"mock_quota_verified","abandon":"mock_outcome_abandoned"}

def replay(events, records):
    by_id={r["attempt_id"]:r for r in records}
    paused=False
    abandoned=set()
    acknowledged=set()
    prev="0"*64
    last=""
    for i,event in enumerate(events,1):
        if set(event)!={"seq","prev","action","reason","target","actor","at","manifest","event_id"}:
            raise CheckpointError("invalid_control_fields")
        body={k:v for k,v in event.items() if k!="event_id"}
        action=event["action"]
        if (event["seq"]!=i or event["prev"]!=prev or event["manifest"]!=MANIFEST_SHA or
                event["event_id"]!=digest(body) or ACTIONS.get(action)!=event["reason"] or
                not isinstance(event["actor"],str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}",event["actor"])):
            raise CheckpointError("invalid_control_chain")
        try:
            stamp=timestamp(datetime.fromisoformat(event["at"]))
        except (ValueError,TypeError):
            raise CheckpointError("invalid_control_time") from None
        if stamp!=event["at"] or stamp<last:
            raise CheckpointError("invalid_control_time")
        target=event["target"]
        if action in ("pause","resume"):
            if target is not None or paused==(action=="pause"):
                raise CheckpointError("invalid_control_transition")
            paused=action=="pause"
        else:
            r=by_id.get(target)
            if not r or not r["finished_at"] or r["finished_at"]>stamp:
                raise CheckpointError("invalid_control_target")
            if action=="abandon":
                if r["state"] not in ("unknown_outcome","quota_pause","failed_terminal") or target in abandoned:
                    raise CheckpointError("attempt_not_abandonable")
                abandoned.add(target)
            elif action=="ack_quota":
                if r["state"]!="provisional" or target in acknowledged:
                    raise CheckpointError("quota_target_invalid")
                acknowledged.add(target)
        prev=event["event_id"]
        last=stamp
    return {"paused":paused,"abandoned":abandoned,"acknowledged":acknowledged}

class ControlJournal(Journal):
    def __init__(self,path):
        super().__init__(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS controls(
            seq INTEGER PRIMARY KEY, event TEXT NOT NULL)""")

    def snapshot(self):
        result=super().snapshot()
        result["control_protocol"]=CONTROL_PROTOCOL
        result["controls"]=[json.loads(r["event"]) for r in
                            self.db.execute("SELECT event FROM controls ORDER BY seq")]
        return result

    def append_control(self,action,actor,*,target=None,now):
        if action not in ACTIONS:
            raise QueueError("unknown_control_action")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            s=self.snapshot()
            events=s["controls"]
            body={"seq":len(events)+1,"prev":events[-1]["event_id"] if events else "0"*64,
                "action":action,"reason":ACTIONS[action],"target":target,"actor":actor,
                "at":timestamp(now),"manifest":MANIFEST_SHA}
            event={**body,"event_id":digest(body)}
            replay(events+[event],s["attempts"])
            self.db.execute("INSERT INTO controls(seq,event) VALUES(?,?)",
                            (event["seq"],canonical(event)))
            self.db.execute("COMMIT")
            return event
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

class ControlledCheckpoint(QueueCheckpoint):
    state_ref=STATE_REF
    journal_class=ControlJournal

    def validate_snapshot(self,snapshot):
        super().validate_snapshot(snapshot)
        if snapshot.get("control_protocol")!=CONTROL_PROTOCOL:
            raise CheckpointError("control_version_mismatch")
        replay(snapshot["controls"],snapshot["attempts"])

    def select(self):
        snapshot=self.journal.snapshot()
        records=snapshot["attempts"]
        controls=replay(snapshot["controls"],records)
        if controls["paused"]:
            return None,"paused_operator"
        if any(r["state"]!="provisional" and r["attempt_id"] not in controls["abandoned"] for r in records):
            return None,"paused_unresolved"
        attempted={r["task_id"] for r in records}
        pending=[t for k,t in self.tasks.items() if k not in attempted]
        if not pending:
            return None,"completed_with_abandoned" if controls["abandoned"] else "completed"
        prior=[r for r in records if r["state"]=="provisional"]
        if prior:
            latest=max(prior,key=lambda r:r["finished_at"])
            quota=latest["result"]["quota"]
            low=(quota["x-ratelimit-remaining-requests"]==0 or
                 (quota["x-ratelimit-remaining-tokens"] is not None and
                  quota["x-ratelimit-remaining-tokens"]<pending[0]["reservation"]))
            if low and latest["attempt_id"] not in controls["acknowledged"]:
                return None,"paused_provider_quota"
        return pending[0],"pending"

def control(root,remote,action,actor,*,target=None,initialize=False):
    cp=ControlledCheckpoint(root,remote,MockProvider(),allow_initialize=initialize and action=="pause")
    try:
        if action=="status":
            s=cp.journal.snapshot()
            _,status=cp.select()
            controls=replay(s["controls"],s["attempts"])
            return {**summarize(cp,0,status),"control_events":len(s["controls"]),
                "abandoned":len(controls["abandoned"]),
                "unresolved":sum(r["state"]!="provisional" and
                    r["attempt_id"] not in controls["abandoned"] for r in s["attempts"])}
        if action=="ack_quota":
            # Only acknowledge the exact currently binding quota observation.
            task,status=cp.select()
            latest=[r for r in cp.journal.snapshot()["attempts"] if r["state"]=="provisional"]
            if status!="paused_provider_quota" or not latest or max(latest,key=lambda r:r["finished_at"])["attempt_id"]!=target:
                raise QueueError("quota_not_currently_binding")
        event=cp.journal.append_control(action,actor,target=target,now=datetime.now(timezone.utc))
        _,status=cp.select()
        cp.publish("Append mock queue control "+action)
        return {"status":status,"event":event,"provider_calls":0}
    finally:
        cp.close()

def dispatch(root,remote,provider=None,*,limit=MAX_BATCH):
    return execute(root,remote,provider or MockProvider(),limit=limit,
                   checkpoint_class=ControlledCheckpoint)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--remote",required=True)
    p.add_argument("--action",choices=("status","pause","resume","ack_quota","abandon","dispatch"),required=True)
    p.add_argument("--actor",default="mock-ci")
    p.add_argument("--target")
    p.add_argument("--initialize",action="store_true")
    p.add_argument("--limit",type=int,default=MAX_BATCH)
    a=p.parse_args()
    if a.action=="dispatch":
        r=dispatch(a.root,a.remote,limit=a.limit)
    else:
        r=control(a.root,a.remote,a.action,a.actor,target=a.target,initialize=a.initialize)
    print(json.dumps(r,sort_keys=True))

if __name__=="__main__":
    main()
