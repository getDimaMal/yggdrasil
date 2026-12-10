"""Retired pilot entry point. No default execution authority or live workflow."""
import os
from pathlib import Path
import subprocess
import sys
import time
from auditor.adapters.github import read_checkout, read_event
from auditor.services.runner import run


def main(*,context=None):
    return run(context=context,env=os.environ,read_checkout=read_checkout,
        read_activation=lambda path:Path(path).read_bytes(),read_event=read_event,
        read_key=lambda:sys.stdin.buffer.read(513),emit=lambda line:print(line,flush=True),
        transport_run=subprocess.run,clock=time.monotonic,sleep=time.sleep)

if __name__=="__main__":
    try:
        main()
    except Exception:
        # Never disclose credentials, raw replies, inputs or provider diagnostics.
        raise SystemExit("academic_live_runner_stopped") from None
