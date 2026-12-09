"""Git-backed checkpoint for the synthetic-only auditor pilot.

A successful non-force push is the pre-call durability barrier. If it fails
(including an ambiguous network outcome), do not submit the provider request.
A fresh runner must fetch the branch before processing. Never store credentials,
source text or real-source results here. This module does not call an LLM.
"""
import json
import os
from pathlib import Path
import subprocess

from attempt_journal import Journal, QueueError

STATE_REF = "refs/heads/state/auditor-synthetic"
DB_NAME = "attempts.sqlite"
SNAPSHOT_NAME = "attempts.json"
FILES = {DB_NAME, SNAPSHOT_NAME}
FORMAT = "sha256"


class CheckpointError(RuntimeError):
    pass


def git(root, *args, allowed=(0,)):
    # Do not emit subprocess stderr, which may include remote diagnostics.
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        result = subprocess.run(["git", "-C", str(root), *args],
            capture_output=True, text=True, env=env, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise CheckpointError("git_unknown_outcome") from None
    if result.returncode not in allowed:
        raise CheckpointError("git_failed_"+args[0])
    return result


class GitCheckpoint:
    state_ref = STATE_REF

    journal_class = Journal

    def validate_snapshot(self, snapshot):
        if any(not r["task_id"].startswith("synthetic-checkpoint:") or
               r["provider"] != "mock" or r["identity"]["source_sha256"] != "synthetic-only"
               for r in snapshot["attempts"]):
            raise CheckpointError("non_synthetic_state_rejected")

    def __init__(self, root, remote, *, allow_initialize=False):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        if any(self.root.iterdir()):
            raise CheckpointError("fresh_directory_required")
        git(self.root, "init", "--object-format="+FORMAT)
        git(self.root, "config", "user.name", "Yggdrasil state bot")
        git(self.root, "config", "user.email", "yggdrasil-state@users.noreply.github.com")
        git(self.root, "remote", "add", "origin", remote)
        listed = git(self.root, "ls-remote", "--exit-code", "--heads",
                     "origin", self.state_ref, allowed=(0,2))
        if listed.returncode == 0:
            git(self.root, "fetch", "--no-tags", "--depth=1", "origin", self.state_ref)
            git(self.root, "checkout", "--detach", "FETCH_HEAD")
            tracked = set(git(self.root,"ls-files").stdout.splitlines())
            if tracked != FILES:
                raise CheckpointError("unexpected_state_tree")
            if any(not (self.root/n).is_file() or (self.root/n).is_symlink() for n in FILES):
                raise CheckpointError("invalid_state_files")
            self.journal = self.journal_class(self.root/DB_NAME)
            try:
                expected = json.loads((self.root/SNAPSHOT_NAME).read_text(encoding="utf-8"))
                if self.journal.snapshot() != expected:
                    raise CheckpointError("snapshot_mismatch")
                self.validate_snapshot(expected)
            except Exception:
                self.journal.close()
                raise
        elif allow_initialize:
            self.journal = self.journal_class(self.root/DB_NAME)
        else:
            raise CheckpointError("state_branch_missing")
        self.closed = False

    def close(self):
        if not self.closed:
            self.journal.close()
            self.closed = True

    def publish(self, message):
        if self.closed:
            raise CheckpointError("checkpoint_closed")
        snapshot = self.journal.snapshot()
        self.validate_snapshot(snapshot)
        (self.root/SNAPSHOT_NAME).write_text(
            json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=False)+"\n",
            encoding="utf-8")
        self.close()  # flush SQLite before staging
        git(self.root,"add","--",DB_NAME,SNAPSHOT_NAME)
        git(self.root,"commit","-m",message)
        head = git(self.root,"rev-parse","HEAD").stdout.strip()
        # Non-force fast-forward push is the optimistic concurrency guard.
        # Never merge or retry stale state automatically.
        git(self.root,"push","origin","HEAD:"+self.state_ref)
        listed = git(self.root,"ls-remote","--exit-code","--heads","origin",self.state_ref)
        if listed.stdout.split()[0] != head:
            raise CheckpointError("remote_head_changed")
        return head
