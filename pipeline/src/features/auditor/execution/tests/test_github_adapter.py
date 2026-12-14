import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from pipeline_composition import compose_github

# Fabricated launch metadata, not execution authority.
from features.auditor.auditor_utils import ValidationError
from features.auditor.execution import execution_publication_service as publication
from features.auditor.execution import github_adapter as github
from features.auditor.tests.fixtures import (
    ACTOR,
    BRANCH,
    DEPLOYMENT,
    EXPERIMENT,
    IDENTITY,
    REPOSITORY,
    ExecutionFixture,
)

MESSAGE = "test: activate reviewed batch"
CONTEXT = replace(IDENTITY, workflow_path=".github/workflows/test-fixture.yml")
WORKFLOW = CONTEXT.workflow


class TestReadEvent(unittest.TestCase):
    def test_rejects_symlink_and_oversized_input(self):
        import tempfile

        from features.auditor.execution.github_adapter import MAX_EVENT_BYTES, read_event

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "input.json"
            path.write_bytes(b"{}")
            self.assertEqual(read_event(path), {})
            link = root / "link.json"
            link.symlink_to(path)
            with self.assertRaisesRegex(ValidationError, "runtime_event_file"):
                read_event(link)
            link.unlink()
            with path.open("wb") as stream:
                stream.truncate(MAX_EVENT_BYTES + 1)
            with self.assertRaisesRegex(ValidationError, "runtime_event_file"):
                read_event(path)


class TestVerifyRunnerContext(unittest.TestCase):
    def setUp(self):
        self.deployment = replace(DEPLOYMENT, credential_ref="PROVIDER_B_SECRET")
        self.before, self.after = "a" * 64, "b" * 64
        self.env = dict(
            GITHUB_ACTIONS="true",
            RUNNER_ENVIRONMENT="github-hosted",
            GITHUB_REPOSITORY=REPOSITORY,
            GITHUB_REF=BRANCH,
            GITHUB_EVENT_NAME="push",
            GITHUB_ACTOR=ACTOR,
            GITHUB_TRIGGERING_ACTOR=ACTOR,
            GITHUB_RUN_ATTEMPT="1",
            GITHUB_WORKFLOW_REF=WORKFLOW,
            GITHUB_WORKFLOW_SHA=self.after,
            GITHUB_SHA=self.after,
            GITHUB_RUN_ID="123",
        )
        self.event = dict(
            ref=BRANCH,
            repository={"full_name": REPOSITORY},
            sender={"login": ACTOR},
            created=False,
            deleted=False,
            forced=False,
            before=self.before,
            after=self.after,
            head_commit={"id": self.after, "message": MESSAGE},
        )

    def check(self, env=None, event=None, **changes):
        return github.verify_runner_context(
            self.env if env is None else env,
            self.event if event is None else event,
            **{
                **dict(
                    head=self.after,
                    parents=[self.before],
                    message=MESSAGE,
                    expected_message=MESSAGE,
                    identity=CONTEXT,
                    deployment=self.deployment,
                ),
                **changes,
            },
        )

    def test_accepts_valid_context(self):
        self.assertEqual(self.check()["run_id"], "123")

    def test_rejects_untrusted_run_context(self):
        for key, value in [
            ("GITHUB_ACTOR", "other"),
            ("GITHUB_TRIGGERING_ACTOR", "other"),
            ("GITHUB_EVENT_NAME", "pull_request"),
            ("GITHUB_RUN_ATTEMPT", "2"),
            ("GITHUB_REF", "refs/heads/dev"),
            ("GITHUB_WORKFLOW_REF", "other"),
            ("RUNNER_ENVIRONMENT", "self-hosted"),
            ("GITHUB_RUN_ID", "0"),
        ]:
            with self.assertRaises(ValidationError):
                self.check(env=dict(self.env, **{key: value}))

    def test_rejects_event_changes(self):
        for key, value in [
            ("forced", True),
            ("created", True),
            ("deleted", True),
            ("sender", {"login": "other"}),
            ("after", "c" * 64),
            ("before", "c" * 64),
            ("head_commit", {"id": self.after, "message": "other"}),
        ]:
            with self.assertRaises(ValidationError):
                self.check(event=dict(self.event, **{key: value}))

    def test_rejects_commit_and_workflow_mismatch(self):
        for changes in [
            dict(head="c" * 64),
            dict(parents=[]),
            dict(parents=[self.before, "c" * 64]),
            dict(message="other"),
            dict(env=dict(self.env, GITHUB_WORKFLOW_SHA="c" * 64)),
        ]:
            with self.assertRaises(ValidationError):
                self.check(**changes)

    def test_rejects_named_credentials(self):
        for key in (
            "PROVIDER_A_API_KEY",
            "PROVIDER_B_SECRET",
            "OTHER_API_KEY",
            "GH_TOKEN",
            "GITHUB_TOKEN",
        ):
            with self.assertRaisesRegex(ValidationError, "runtime_credential_environment"):
                self.check(env=dict(self.env, **{key: "fixture"}))


class TestObserveWorkflow(unittest.TestCase):
    def setUp(self):
        self.fixture = ExecutionFixture()

    def test_requires_matching_workflow_and_job(self):
        for target, key, value in (
            ("run", "workflow_id", self.fixture.run["workflow_id"] + 1),
            ("run", "run_attempt", 2),
            ("run", "head_sha", "f" * 64),
            ("run", "event", "pull_request"),
            ("run", "head_repository", {"full_name": "other/repo"}),
            ("job", "name", "verify"),
            ("job", "run_id", 124),
            ("job", "url", "https://invalid.example/jobs/456"),
            ("job", "status", "completed"),
        ):
            run, job = deepcopy(self.fixture.run), deepcopy(self.fixture.job)
            (run if target == "run" else job)[key] = value
            with self.subTest(target=target, key=key), self.assertRaises(ValidationError):
                compose_github().observe_workflow(
                    run,
                    job,
                    run_id=self.fixture.binding["run_id"],
                    activation_sha=self.fixture.binding["activation_sha"],
                    phase="claim",
                    identity=IDENTITY,
                )


class TestReadCheckout(unittest.TestCase):
    def test_uses_explicit_git_timeout(self):
        from subprocess import CompletedProcess
        from unittest.mock import patch

        from features.auditor.execution.github_adapter import read_checkout

        with patch(
            "features.auditor.execution.github_adapter.subprocess.run",
            side_effect=[
                CompletedProcess([], 0, stdout=b"head parent"),
                CompletedProcess([], 0, stdout=b""),
                CompletedProcess([], 0, stdout=b"A\tactivation.json"),
                CompletedProcess([], 0, stdout=b"message"),
            ],
        ) as run:
            self.assertEqual(read_checkout(timeout_seconds=13)["head"], "head")
            self.assertEqual([c.kwargs["timeout"] for c in run.call_args_list], [13] * 4)


class TestDecodeReceiptLines(unittest.TestCase):
    def setUp(self):
        self.fixture = ExecutionFixture()

    def test_rejects_missing_duplicate_or_reordered_chunks(self):
        lines = publication.encode_runner_receipt(
            self.fixture.runner, self.fixture.batch, self.fixture.head, experiment=EXPERIMENT
        )
        from features.auditor.execution.github_adapter import decode_receipt_lines

        for rows in (lines[:-1], lines + lines, lines[::-1]):
            with self.assertRaises(ValidationError):
                decode_receipt_lines("\n".join(rows))

    def test_rejects_unsupported_marker(self):
        lines = publication.encode_runner_receipt(
            self.fixture.runner, self.fixture.batch, self.fixture.head, experiment=EXPERIMENT
        )
        old = "\n".join(
            line.replace("AUDITOR-LIVE-RECEIPT", "LEGACY-LIVE-RECEIPT") for line in lines
        )
        from features.auditor.execution.github_adapter import decode_receipt_lines

        with self.assertRaisesRegex(ValidationError, "live_log_chunks"):
            decode_receipt_lines(old)
