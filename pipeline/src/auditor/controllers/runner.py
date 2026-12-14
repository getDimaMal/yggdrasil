"""Explicit experiment entry point. No default execution authority."""

import os
import re
import subprocess
import sys
import time
from pathlib import Path

from auditor.adapters.github import read_checkout, read_event
from auditor.auditor_composition import (
    compose_active_experiment,
    compose_authorization,
    compose_planning,
)
from auditor.auditor_utils import require
from auditor.experiment import MAX_CONFIG_BYTES, ExperimentService, LearningCommonsAdapter
from auditor.models.context import ExecutionContext, ExecutionTrust
from auditor.owner_service import compose_journal
from auditor.protocols import academic_alignment
from auditor.services.runner import admit_activation, run


def read_activation(path):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), "academic_activation_config")
    with path.open("rb") as stream:
        raw = stream.read(MAX_CONFIG_BYTES + 1)
    require(0 < len(raw) <= MAX_CONFIG_BYTES, "academic_activation_config")
    return raw


def compose_workflow(*, root, env):
    """Use protected environment pins, never the activation's claimed trust."""
    require(env.get("AUDITOR_LIVE_ENABLED") == "true", "workflow_disabled")
    owner = env.get("AUDITOR_EXPERIMENT_DIRECTORY", "")
    require(
        re.fullmatch(
            r"data/studies/[a-z0-9]+(?:-[a-z0-9]+)*/experiments/[a-z0-9]+(?:-[a-z0-9]+)*", owner
        ),
        "workflow_experiment",
    )
    ref = "refs/heads/experiment/" + owner.rsplit("/", 1)[-1]
    require(env.get("GITHUB_REF") == ref, "workflow_experiment")
    require(
        env.get("GITHUB_EVENT_NAME") == "push"
        and env.get("GITHUB_RUN_ATTEMPT") == "1"
        and env.get("GITHUB_ACTOR") == env.get("GITHUB_TRIGGERING_ACTOR")
        and bool(env.get("GITHUB_ACTOR")),
        "runtime_context",
    )
    root = Path(root).resolve()
    trust = ExecutionTrust(
        root / owner / "infrastructure.json",
        env.get("AUDITOR_INFRASTRUCTURE_SHA256", ""),
        env.get("AUDITOR_PROFILE_BLOB", ""),
        env.get("AUDITOR_CREDENTIAL_REF", ""),
    )
    experiment, context = compose_active_experiment(
        repository_root=root,
        deployment=trust,
        reviewed_revision=env.get("AUDITOR_REVIEWED_REVISION", ""),
        method=academic_alignment,
    )
    identity = context.identity
    require(
        identity.ref == ref
        and identity.repository == env.get("GITHUB_REPOSITORY")
        and identity.actor == env.get("GITHUB_ACTOR")
        and identity.workflow == env.get("GITHUB_WORKFLOW_REF")
        and identity.job_key == env.get("GITHUB_JOB"),
        "execution_workflow_binding",
    )
    return experiment, context


def workflow_preflight(*, experiment, context, env):
    """Credential-free admission using actual checkout and remote reservation."""
    store, _, before, binding = admit_activation(
        context=context,
        authorization=compose_authorization(experiment),
        store=compose_journal(context=context, experiment=experiment),
        env=env,
        read_checkout=lambda: read_checkout(
            timeout_seconds=context.runtime.checkout_git_timeout_seconds
        ),
        read_activation=read_activation,
        read_event=read_event,
    )
    require(store.read() == (binding["activation_sha"], before[1]), "academic_claim_changed")


def main(*, experiment=None, context=None):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require(type(experiment) is ExperimentService, "execution_experiment_missing")
    source = LearningCommonsAdapter()
    return run(
        context=context,
        experiment=experiment,
        planning=compose_planning(experiment),
        authorization=compose_authorization(experiment),
        store=compose_journal(context=context, experiment=experiment),
        source_stream=source.stream_source,
        verify_node=source.verify_node,
        env=os.environ,
        read_checkout=lambda: read_checkout(
            timeout_seconds=context.runtime.checkout_git_timeout_seconds
        ),
        read_activation=read_activation,
        read_event=read_event,
        read_key=lambda: sys.stdin.buffer.read(513),
        emit=lambda line: print(line, flush=True),
        transport_run=subprocess.run,
        clock=time.monotonic,
        sleep=time.sleep,
        diagnose=lambda line: print(line, flush=True),
    )


if __name__ == "__main__":
    try:
        require(sys.argv[1:] in (["--preflight"], ["--execute"]), "workflow_command")
        experiment, context = compose_workflow(root=Path.cwd(), env=os.environ)
        if sys.argv[1] == "--preflight":
            workflow_preflight(experiment=experiment, context=context, env=os.environ)
            print("Pinned activation and owner reservation verified; no credential read")
        else:
            main(experiment=experiment, context=context)
    except Exception:
        # Never disclose credentials, raw replies, inputs or provider diagnostics.
        raise SystemExit("academic_live_runner_stopped") from None
