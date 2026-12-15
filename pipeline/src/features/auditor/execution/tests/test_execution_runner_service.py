import unittest
from types import SimpleNamespace

from features.auditor.auditor_utils import ValidationError
from features.auditor.execution.execution_runner_service import _phase, _wait_for_claim
from features.auditor.models.infrastructure_model import RuntimePolicy, TransportPolicy


class TestWaitForClaim(unittest.TestCase):
    def test_obeys_runtime_poll_interval_and_deadline(self):
        for wait, poll, expected in ((7, 3, [3, 3, 1]), (4, 2, [2, 2])):
            with self.subTest(wait=wait, poll=poll):
                now = 0
                sleeps = []
                reads = []
                before = ("fixture", {})

                def clock():
                    return now

                def sleep(delay):
                    nonlocal now
                    sleeps.append(delay)
                    now += delay

                def read():
                    reads.append(now)
                    return before

                with self.assertRaisesRegex(ValidationError, "academic_claim_timeout"):
                    _wait_for_claim(
                        SimpleNamespace(read=read),
                        before,
                        {"activation_sha": before[0]},
                        identity=None,
                        authorization=None,
                        runtime=RuntimePolicy(wait, poll, TransportPolicy(10, 60), 30),
                        clock=clock,
                        sleep=sleep,
                    )
                self.assertEqual(sleeps, expected)
                self.assertEqual(now, wait)
                self.assertTrue(all(t < wait for t in reads))

    def test_rejects_read_after_deadline(self):
        now = 0

        def read():
            nonlocal now
            now = 8
            return ("new", {"batches": []})

        with self.assertRaisesRegex(ValidationError, "academic_claim_timeout"):
            _wait_for_claim(
                SimpleNamespace(read=read),
                ("old", {}),
                {"activation_sha": "activation"},
                identity=None,
                authorization=None,
                runtime=RuntimePolicy(7, 3, TransportPolicy(10, 60), 30),
                clock=lambda: now,
                sleep=lambda _: self.fail("unexpected sleep"),
            )

    def test_head_conflicts_are_bounded_by_claim_deadline(self):
        now = 0
        reads = []
        sleeps = []

        def read():
            reads.append(now)
            raise ValidationError("store_head_changed")

        def sleep(delay):
            nonlocal now
            sleeps.append(delay)
            now += delay

        with self.assertRaisesRegex(ValidationError, "^academic_claim_timeout$"):
            _wait_for_claim(
                SimpleNamespace(read=read),
                ("old", {}),
                {"activation_sha": "activation"},
                identity=None,
                authorization=None,
                runtime=RuntimePolicy(7, 3, TransportPolicy(10, 60), 30),
                clock=lambda: now,
                sleep=sleep,
            )

        self.assertEqual(reads, [0, 3, 6])
        self.assertEqual(sleeps, [3, 3, 1])

    def test_other_read_errors_fail_closed_without_retry(self):
        for code in (
            "journal_not_append_only",
            "git_operation_unknown",
            "store_profile_binding",
            "store_history",
        ):
            with self.subTest(code=code):
                reads = []

                def read():
                    reads.append(True)
                    raise ValidationError(code)

                with self.assertRaisesRegex(ValidationError, "^" + code + "$"):
                    _wait_for_claim(
                        SimpleNamespace(read=read),
                        ("old", {}),
                        {"activation_sha": "activation"},
                        identity=None,
                        authorization=None,
                        runtime=RuntimePolicy(7, 3, TransportPolicy(10, 60), 30),
                        clock=lambda: 0,
                        sleep=lambda _: self.fail("unexpected retry"),
                    )
                self.assertEqual(len(reads), 1)


class TestPhase(unittest.TestCase):
    def test_reports_completed_phase(self):
        messages = []
        with _phase("receipt", messages.append):
            pass
        self.assertEqual(
            messages,
            ["AUDITOR-RUNNER-PHASE receipt started", "AUDITOR-RUNNER-PHASE receipt completed"],
        )

    def test_reports_reviewed_code_without_suppressing_error(self):
        messages = []
        with self.assertRaisesRegex(ValidationError, "^store_head_changed$"):
            with _phase("claim_wait", messages.append):
                raise ValidationError("store_head_changed")
        self.assertEqual(messages[-1], "AUDITOR-RUNNER-PHASE claim_wait failed store_head_changed")

    def test_never_reports_unreviewed_exception_text(self):
        for error, code in (
            (ValidationError("private response text"), "validation_failed"),
            (RuntimeError("private credential text"), "unexpected_error"),
        ):
            with self.subTest(code=code):
                messages = []
                with self.assertRaises(type(error)):
                    with _phase("credential", messages.append):
                        raise error
                self.assertEqual(
                    messages,
                    [
                        "AUDITOR-RUNNER-PHASE credential started",
                        "AUDITOR-RUNNER-PHASE credential failed " + code,
                    ],
                )
