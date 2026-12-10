"""GitHub Actions context verification; never an inference authority."""
import subprocess

from auditor.execution import REPOSITORY, BRANCH, ACTOR
from auditor.ledger import HEX, require
from auditor.adapters import ValidationError

SECRET_NAMES = ("GROQ_API_KEY", "OPENROUTER_API_KEY", "GH_TOKEN", "GITHUB_TOKEN")
MAX_EVENT_BYTES = 2_000_000

def verify_context(env, event, *, head, parents, message, expected_message, expected_workflow):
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
