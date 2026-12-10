"""Read-only GitHub Actions runtime preflight; never an inference authority."""
import json
import os
from pathlib import Path
import subprocess

from auditor.execution import REPOSITORY, BRANCH, ACTOR
from auditor.store import GitReservationStore, GENESIS
from auditor.ledger import HEX, require
from auditor.adapters import ValidationError

MESSAGE = "YGG-046 verify read-only auditor runtime"
WORKFLOW = REPOSITORY + "/.github/workflows/knowledge-release-v01.yml@" + BRANCH
SECRET_NAMES = ("GROQ_API_KEY", "OPENROUTER_API_KEY", "GH_TOKEN", "GITHUB_TOKEN")
MAX_EVENT_BYTES = 2_000_000

def verify_context(env, event, *, head, parents, message, expected_message=MESSAGE, expected_workflow=WORKFLOW):
    """Cross-check Actions context and checked-out Git objects.

    This is a consistency check inside a reviewed workflow, not independent
    cryptographic runner attestation. Never accept caller metadata as
    authority for a real API request.
    """
    require(env.get("GITHUB_ACTIONS") == "true"
            and env.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and env.get("GITHUB_REPOSITORY") == REPOSITORY
            and env.get("GITHUB_REF") == BRANCH
            and env.get("GITHUB_EVENT_NAME") == "push"
            and env.get("GITHUB_ACTOR") == ACTOR
            and env.get("GITHUB_TRIGGERING_ACTOR") == ACTOR
            and env.get("GITHUB_RUN_ATTEMPT") == "1"
            and env.get("GITHUB_WORKFLOW_REF") == expected_workflow, "runtime_context")
    run = env.get("GITHUB_RUN_ID", "")
    require(isinstance(run,str) and run.isascii() and run.isdigit()
            and 0 < len(run) <= 24 and run[0] != "0", "runtime_run_id")
    require(not any(env.get(k) for k in SECRET_NAMES), "runtime_credential_environment")
    require(isinstance(event, dict) and event.get("ref") == BRANCH
            and event.get("repository",{}).get("full_name") == REPOSITORY
            and event.get("sender",{}).get("login") == ACTOR
            and all(event.get(k) is False for k in ("created","deleted","forced")),
            "runtime_event")
    before, after = event.get("before"), event.get("after")
    require(all(isinstance(s,str) and HEX.fullmatch(s) for s in (before,after,head))
            and before != after and after == head == env.get("GITHUB_SHA")
            and env.get("GITHUB_WORKFLOW_SHA") == head
            and parents == [before], "runtime_revision")
    commit = event.get("head_commit")
    require(isinstance(commit,dict) and commit.get("id") == head
            and commit.get("message") == message == expected_message, "runtime_message")
    return {"run_id":run,"revision":head,"parent_revision":before,
            "event":"push","first_attempt":True,"credentials_in_named_env":False}

def git(*args):
    try:
        p = subprocess.run(["git",*args], capture_output=True, check=False, timeout=30)
    except (OSError,subprocess.TimeoutExpired):
        raise ValidationError("runtime_git_error") from None
    require(p.returncode == 0, "runtime_git_error")
    return p.stdout.decode().strip()

def main():
    # The workflow fetches exactly two generations of the triggering commit.
    # No token is injected into the process; public Git reads only.
    path = Path(os.environ["GITHUB_EVENT_PATH"])
    require(path.is_file() and path.stat().st_size <= MAX_EVENT_BYTES, "runtime_event_file")
    event = json.loads(path.read_bytes())
    lineage = git("rev-list","--parents","-n","1","HEAD").split()
    result = verify_context(os.environ,event,head=lineage[0],parents=lineage[1:],
                            message=git("show","-s","--format=%B","HEAD"))
    require(not git("status","--porcelain"), "runtime_dirty_checkout")
    store = GitReservationStore()
    head,state = store.read()
    require(head == GENESIS and state["batches"] == [], "runtime_expected_empty_journal")
    result.update(journal_head=head, journal_batches=0, mode="read_only_preflight",
                  inference_calls=0, journal_writes=0, execution_authorized=False)
    print(json.dumps(result, sort_keys=True))

if __name__ == "__main__":
    try:
        main()
    except (ValidationError,ValueError,KeyError,TypeError,AttributeError,OSError,IndexError):
        raise SystemExit("auditor_runtime_preflight_failed") from None
