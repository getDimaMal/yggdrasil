"""Retired pilot entry point. No default execution authority or live workflow."""
import os
from pathlib import Path
import subprocess
import sys
import time
from auditor.adapters.github import read_checkout, read_event
from auditor.services.runner import run
from auditor.services.experiment import Experiment
from auditor.adapters.sources import stream_frozen_source, verify_node
from auditor.models.context import ExecutionContext
from auditor.models.integrity import require


def main(*,experiment=None,context=None):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require(type(experiment) is Experiment, "execution_experiment_missing")
    return run(context=context,experiment=experiment,
        source_stream=stream_frozen_source,verify_node=verify_node,env=os.environ,
        read_checkout=lambda:read_checkout(timeout_seconds=context.runtime.checkout_git_timeout_seconds),
        read_activation=lambda path:Path(path).read_bytes(),read_event=read_event,
        read_key=lambda:sys.stdin.buffer.read(513),emit=lambda line:print(line,flush=True),
        transport_run=subprocess.run,clock=time.monotonic,sleep=time.sleep)

if __name__=="__main__":
    try:
        main()
    except Exception:
        # Never disclose credentials, raw replies, inputs or provider diagnostics.
        raise SystemExit("academic_live_runner_stopped") from None
