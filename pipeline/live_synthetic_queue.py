"""One-time, three-task Groq queue pilot using original synthetic fixtures.

No real-source loader, schedule, paid fallback, quota override or retry.
State must be initialized explicitly for the first approved pilot only.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path

from ai_analytical_auditor import encode
from git_checkpoint import CheckpointError
from llm_providers import GroqProvider, GROQ_MODEL, GROQ_MAX_OUTPUT
from synthetic_queue import QueueCheckpoint, manifest, MANIFEST_SHA, execute, choose

STATE_REF="refs/heads/state/auditor-queue-groq-v1"
MAX_TASKS=3
# Deliberately small pilot caps, NOT a provider-enforced billing limit.
LIMITS={"max_daily_calls":3,"max_daily_tokens":15000,
        "max_minute_calls":2,"max_minute_tokens":7500}

class LiveCheckpoint(QueueCheckpoint):
    state_ref=STATE_REF
    provider_name="groq"
    reservation_limits=LIMITS

    def prepare_tasks(self,provider):
        if provider.name!="groq" or provider.model!=GROQ_MODEL:
            raise ValueError("unsupported_live_provider")
        tasks={}
        for t in manifest()["tasks"]:
            body=provider.prepare(t["payload"])
            sha=hashlib.sha256(encode(body)).hexdigest()
            reservation=len(encode(body))+GROQ_MAX_OUTPUT
            if reservation>LIMITS["max_minute_tokens"]:
                raise ValueError("reservation_limit")
            tasks[t["task_id"]]={**t,"body":body,"reservation":reservation,
                "identity":{"task_id":t["task_id"],"source_sha256":MANIFEST_SHA,
                "protocol":"synthetic-queue-groq-v1","provider":"groq",
                "model":GROQ_MODEL,"request_sha256":sha}}
        if len(tasks)!=MAX_TASKS:
            raise ValueError("pilot_manifest_size")
        return tasks

    def select(self):
        records=self.journal.snapshot()["attempts"]
        task,status=choose(records,self.tasks)
        # Do not use missing provider headers as permission for another call.
        if task and records:
            latest=max(records,key=lambda r:r["finished_at"])
            q=latest["result"]["quota"]
            if any(v is None for v in q.values()):
                return None,"paused_missing_quota_headers"
        return task,status

def run(root,remote,*,key="",limit=2,initialize=False,verify_only=False,
        provider=None):
    if initialize and verify_only:
        raise ValueError("invalid_initialization")
    return execute(root,remote,provider or GroqProvider(),key=key,limit=limit,
                   initialize=initialize,verify_only=verify_only,
                   checkpoint_class=LiveCheckpoint)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--remote",required=True)
    p.add_argument("--limit",type=int,default=2)
    p.add_argument("--initialize",action="store_true")
    p.add_argument("--verify-only",action="store_true")
    a=p.parse_args()
    key=os.environ.pop("GROQ_API_KEY","")
    try:
        report=run(a.root,a.remote,key=key,limit=a.limit,
                   initialize=a.initialize,verify_only=a.verify_only)
    except (ValueError,CheckpointError):
        print("Live queue stopped: invalid configuration or checkpoint failure; no retry.")
        raise SystemExit(1) from None
    print(json.dumps(report,sort_keys=True))

if __name__=="__main__":
    main()
