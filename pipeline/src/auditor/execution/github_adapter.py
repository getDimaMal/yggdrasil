"""
Translate and validate GitHub metadata and checked-out Git facts.

These checks are consistency/provenance checks, not execution authority.
"""

import base64
import json
import re
import subprocess
from pathlib import Path

from auditor.auditor_utils import HEX, ValidationError, digest, encode, require
from auditor.models.context import ExecutionTrust
from auditor.models.infrastructure import MAX_CHECKOUT_GIT_TIMEOUT_SECONDS, WorkflowIdentity
from auditor.models.receipts import MAX_RESULT_BYTES


def _observed_id(value):
    require(type(value) is int and 0 < value < 10**24, "controller_observed_id")
    return str(value)


class GitHubAdapter:
    """Bind GitHub observations to the reviewed journal contract."""

    def __init__(self, journal):
        self._journal = journal

    def validate_observation(self, observation, *, run_id, activation_sha, phase, identity):
        """Check persisted or freshly observed metadata, not cryptographic attestation."""
        require(type(identity) is WorkflowIdentity, "execution_identity_missing")
        require(phase in ("claim", "finalize", "close"), "controller_phase")
        require(
            isinstance(observation, dict) and set(observation) == self._journal.OBSERVATION_FIELDS,
            "controller_observation",
        )
        o = observation
        require(
            o["repository"] == identity.repository
            and o["workflow"] == identity.workflow
            and type(o["workflow_id"]) is int
            and o["workflow_id"] == identity.workflow_id
            and o["workflow_name"] == identity.workflow_name
            and o["job"] == identity.job_name
            and o["run_id"] == run_id
            and o["event"] == "push"
            and o["branch"] == identity.ref
            and o["head_sha"] == o["activation_sha"] == activation_sha
            and isinstance(activation_sha, str)
            and HEX.fullmatch(activation_sha)
            and type(o["run_attempt"]) is int
            and o["run_attempt"] == 1,
            "controller_observed_identity",
        )
        for k in ("run_id", "job_id"):
            ident = o[k]
            require(
                isinstance(ident, str)
                and ident.isascii()
                and ident.isdigit()
                and 0 < len(ident) <= 24
                and ident[0] != "0",
                "controller_observed_id",
            )
        if phase == "close":
            self._journal.validate_terminal_observation(o)
        else:
            status, conclusion = (
                ("in_progress", None) if phase == "claim" else ("completed", "success")
            )
            require(
                o["workflow_status"] == o["job_status"] == status
                and o["workflow_conclusion"] == o["job_conclusion"] == conclusion,
                "controller_observed_status",
            )
        return o

    def observe_workflow(self, run, job, *, run_id, activation_sha, phase, identity):
        """Bind trusted GitHub run and job API records to the actual activation."""
        require(type(identity) is WorkflowIdentity, "execution_identity_missing")
        require(isinstance(run, dict) and isinstance(job, dict), "controller_observation")
        repository, head_repository = run.get("repository"), run.get("head_repository")
        require(
            isinstance(repository, dict)
            and isinstance(head_repository, dict)
            and repository.get("full_name")
            == head_repository.get("full_name")
            == identity.repository,
            "controller_observed_repository",
        )
        observed_run, observed_job = _observed_id(run.get("id")), _observed_id(job.get("id"))
        api = "https://api.github.com/repos/" + repository["full_name"] + "/actions/"
        require(
            _observed_id(job.get("run_id")) == observed_run
            and job.get("run_url") == api + "runs/" + observed_run
            and job.get("url") == api + "jobs/" + observed_job
            and run.get("path") == identity.workflow_path
            and job.get("workflow_name") == run.get("name")
            and job.get("head_branch") == run.get("head_branch")
            and job.get("head_sha") == run.get("head_sha")
            and type(job.get("run_attempt")) is int
            and job["run_attempt"] == run.get("run_attempt"),
            "controller_observed_job",
        )
        require(isinstance(run.get("head_branch"), str), "controller_observed_branch")
        branch = "refs/heads/" + run["head_branch"]
        observed = {
            "repository": repository["full_name"],
            "workflow": repository["full_name"] + "/" + run["path"] + "@" + branch,
            "workflow_id": run.get("workflow_id"),
            "workflow_name": run.get("name"),
            "run_id": observed_run,
            "job_id": observed_job,
            "job": job.get("name"),
            "run_attempt": run.get("run_attempt"),
            "event": run.get("event"),
            "branch": branch,
            "head_sha": run.get("head_sha"),
            "activation_sha": job.get("head_sha"),
            "workflow_status": run.get("status"),
            "job_status": job.get("status"),
            "workflow_conclusion": run.get("conclusion"),
            "job_conclusion": job.get("conclusion"),
        }
        return self.validate_observation(
            observed, run_id=run_id, activation_sha=activation_sha, phase=phase, identity=identity
        )

    def verify_observation_continuity(self, claim, final, *, identity, phase="finalize"):
        """A receipt or terminal observation must come from the claimed job."""
        require(phase in ("finalize", "close"), "controller_phase")
        initial = self.validate_observation(
            claim.get("observation"),
            run_id=claim["run_id"],
            activation_sha=claim["activation_sha"],
            phase="claim",
            identity=identity,
        )
        self.validate_observation(
            final,
            run_id=claim["run_id"],
            activation_sha=claim["activation_sha"],
            phase=phase,
            identity=identity,
        )
        require(
            all(
                initial[k] == final[k]
                for k in self._journal.OBSERVATION_FIELDS - self._journal.OBSERVATION_STATUS_FIELDS
            ),
            "controller_observed_job_changed",
        )
        return final


GIT_SECRET_NAMES = ("GH_TOKEN", "GITHUB_TOKEN")
MAX_EVENT_BYTES = 2_000_000


def verify_runner_context(
    env, event, *, head, parents, message, expected_message, identity, deployment
):
    """
    Cross-check Actions context and checked-out Git objects.

    This is a consistency check inside a reviewed workflow, not independent
    cryptographic runner attestation. Never accept caller metadata as
    authority for a real API request.
    """
    require(type(identity) is WorkflowIdentity, "execution_identity_missing")
    require(
        env.get("GITHUB_ACTIONS") == "true"
        and env.get("RUNNER_ENVIRONMENT") == "github-hosted"
        and env.get("GITHUB_REPOSITORY") == identity.repository
        and env.get("GITHUB_REF") == identity.ref
        and env.get("GITHUB_EVENT_NAME") == "push"
        and env.get("GITHUB_ACTOR") == identity.actor
        and env.get("GITHUB_TRIGGERING_ACTOR") == identity.actor
        and env.get("GITHUB_RUN_ATTEMPT") == "1"
        and env.get("GITHUB_WORKFLOW_REF") == identity.workflow,
        "runtime_context",
    )
    run = env.get("GITHUB_RUN_ID", "")
    require(
        isinstance(run, str)
        and run.isascii()
        and run.isdigit()
        and 0 < len(run) <= 24
        and run[0] != "0",
        "runtime_run_id",
    )
    # Reject reviewed secret names and other API keys, including retired providers.
    require(type(deployment) is ExecutionTrust, "deployment_trust")
    secret_names = (deployment.credential_ref, *GIT_SECRET_NAMES)
    require(
        not any(
            value
            for name, value in env.items()
            if name in secret_names or name.endswith("_API_KEY")
        ),
        "runtime_credential_environment",
    )
    require(
        isinstance(event, dict)
        and event.get("ref") == identity.ref
        and event.get("repository", {}).get("full_name") == identity.repository
        and event.get("sender", {}).get("login") == identity.actor
        and all(event.get(k) is False for k in ("created", "deleted", "forced")),
        "runtime_event",
    )
    before, after = event.get("before"), event.get("after")
    require(
        all(isinstance(s, str) and HEX.fullmatch(s) for s in (before, after, head))
        and before != after
        and after == head == env.get("GITHUB_SHA")
        and env.get("GITHUB_WORKFLOW_SHA") == head
        and parents == [before],
        "runtime_revision",
    )
    commit = event.get("head_commit")
    require(
        isinstance(commit, dict)
        and commit.get("id") == head
        and commit.get("message") == message == expected_message,
        "runtime_message",
    )
    return {
        "run_id": run,
        "revision": head,
        "parent_revision": before,
        "event": "push",
        "first_attempt": True,
        "credentials_in_named_env": False,
    }


def git(*args, timeout_seconds):
    require(
        type(timeout_seconds) is int and 0 < timeout_seconds <= MAX_CHECKOUT_GIT_TIMEOUT_SECONDS,
        "runtime_git_timeout",
    )
    try:
        p = subprocess.run(
            ["git", *args], capture_output=True, check=False, timeout=timeout_seconds
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ValidationError("runtime_git_error") from None
    require(p.returncode == 0, "runtime_git_error")
    return p.stdout.decode().strip()


def read_event(path):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), "runtime_event_file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_EVENT_BYTES + 1)
    require(0 < len(raw) <= MAX_EVENT_BYTES, "runtime_event_file")
    return json.loads(raw)


def read_checkout(*, timeout_seconds):
    """Read the actual clean checkout and its single-parent activation facts."""

    def read(*args):
        return git(*args, timeout_seconds=timeout_seconds)

    lineage = read("rev-list", "--parents", "-n", "1", "HEAD").split()
    require(len(lineage) == 2 and not read("status", "--porcelain"), "runtime_dirty_checkout")
    return {
        "head": lineage[0],
        "parents": lineage[1:],
        "changes": read(
            "diff-tree", "--no-commit-id", "--name-status", "-r", lineage[1], lineage[0]
        ).splitlines(),
        "message": read("show", "-s", "--format=%B", "HEAD"),
    }


RECEIPT_MARKER = "AUDITOR-LIVE-RECEIPT"
RECEIPT_CHUNK = 1800


def encode_receipt_lines(bundle):
    """Transport a validated receipt as bounded canonical JSON chunks."""
    raw = encode(bundle)
    require(len(raw) <= MAX_RESULT_BYTES, "result_size")
    b64 = base64.b64encode(raw).decode("ascii")
    parts = [b64[i : i + RECEIPT_CHUNK] for i in range(0, len(b64), RECEIPT_CHUNK)]
    return [f"{RECEIPT_MARKER} {i + 1}/{len(parts)} {digest(raw)} {p}" for i, p in enumerate(parts)]


def decode_receipt_lines(logs, *, marker=RECEIPT_MARKER):
    """Verify transport ordering, size, hash and canonical representation only."""
    require(isinstance(logs, str) and len(logs) <= 4_000_000, "live_log_size")
    rows = [line[line.index(marker) :] for line in logs.splitlines() if marker in line]
    require(0 < len(rows) <= 80, "live_log_chunks")
    parts = []
    sha = None
    for i, row in enumerate(rows, 1):
        m = re.fullmatch(
            re.escape(marker) + r" (\d+)/(\d+) ([0-9a-f]{64}) ([A-Za-z0-9+/=]{1,1800})", row
        )
        require(m is not None, "live_log_format")
        require(
            int(m[1]) == i and int(m[2]) == len(rows) and (sha is None or sha == m[3]),
            "live_log_order",
        )
        sha = m[3]
        parts.append(m[4])
    raw = base64.b64decode("".join(parts), validate=True)
    require(len(raw) <= MAX_RESULT_BYTES and digest(raw) == sha, "live_log_digest")
    bundle = json.loads(raw)
    require(raw == encode(bundle), "live_log_encoding")
    return bundle, sha
