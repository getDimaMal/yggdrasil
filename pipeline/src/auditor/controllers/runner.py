"""Explicit experiment entry point. No default execution authority."""
import os
from pathlib import Path
import subprocess
import sys
import time
from auditor.adapters.github import read_checkout, read_event
from auditor.services.runner import run
from auditor.services.authorization import MAX_CONFIG_BYTES
from auditor.services.experiment import Experiment
from auditor.adapters.learning_commons import stream_frozen_source, verify_node
from auditor.models.context import ExecutionContext
from auditor.models.integrity import require


def read_activation(path):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), "academic_activation_config")
    with path.open("rb") as stream:
        raw = stream.read(MAX_CONFIG_BYTES + 1)
    require(0 < len(raw) <= MAX_CONFIG_BYTES, "academic_activation_config")
    return raw


def main(*,experiment=None,context=None):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require(type(experiment) is Experiment, "execution_experiment_missing")
    return run(context=context,experiment=experiment,
        source_stream=stream_frozen_source,verify_node=verify_node,env=os.environ,
        read_checkout=lambda:read_checkout(timeout_seconds=context.runtime.checkout_git_timeout_seconds),
        read_activation=read_activation,read_event=read_event,
        read_key=lambda:sys.stdin.buffer.read(513),emit=lambda line:print(line,flush=True),
        transport_run=subprocess.run,clock=time.monotonic,sleep=time.sleep,
        diagnose=lambda line:print(line,flush=True))

if __name__=="__main__":
    try:
        main()
    except Exception:
        # Never disclose credentials, raw replies, inputs or provider diagnostics.
        raise SystemExit("academic_live_runner_stopped") from None
