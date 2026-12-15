from types import SimpleNamespace

import pytest
from features.auditor.auditor_utils import ValidationError
from features.auditor.execution.execution_runner_service import _phase, _wait_for_claim
from features.auditor.models.infrastructure_model import RuntimePolicy, TransportPolicy


def test_obeys_runtime_poll_interval_and_deadline(subtests):
    for wait, poll, expected in ((7, 3, [3, 3, 1]), (4, 2, [2, 2])):
        with subtests.test(wait=wait, poll=poll):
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

            with pytest.raises(ValidationError, match="academic_claim_timeout"):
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
            assert sleeps == expected
            assert now == wait
            assert all(t < wait for t in reads)


def test_rejects_read_after_deadline():
    now = 0

    def read():
        nonlocal now
        now = 8
        return ("new", {"batches": []})

    with pytest.raises(ValidationError, match="academic_claim_timeout"):
        _wait_for_claim(
            SimpleNamespace(read=read),
            ("old", {}),
            {"activation_sha": "activation"},
            identity=None,
            authorization=None,
            runtime=RuntimePolicy(7, 3, TransportPolicy(10, 60), 30),
            clock=lambda: now,
            sleep=lambda _: pytest.fail("unexpected sleep"),
        )


def test_head_conflicts_are_bounded_by_claim_deadline():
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

    with pytest.raises(ValidationError, match="^academic_claim_timeout$"):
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

    assert reads == [0, 3, 6]
    assert sleeps == [3, 3, 1]


def test_other_read_errors_fail_closed_without_retry(subtests):
    for code in (
        "journal_not_append_only",
        "git_operation_unknown",
        "store_profile_binding",
        "store_history",
    ):
        with subtests.test(code=code):
            reads = []

            def read():
                reads.append(True)
                raise ValidationError(code)

            with pytest.raises(ValidationError, match="^" + code + "$"):
                _wait_for_claim(
                    SimpleNamespace(read=read),
                    ("old", {}),
                    {"activation_sha": "activation"},
                    identity=None,
                    authorization=None,
                    runtime=RuntimePolicy(7, 3, TransportPolicy(10, 60), 30),
                    clock=lambda: 0,
                    sleep=lambda _: pytest.fail("unexpected retry"),
                )
            assert len(reads) == 1


def test_reports_completed_phase():
    messages = []
    with _phase("receipt", messages.append):
        pass
    assert (
        messages == ["AUDITOR-RUNNER-PHASE receipt started", "AUDITOR-RUNNER-PHASE receipt completed"]
    )


def test_reports_reviewed_code_without_suppressing_error():
    messages = []
    with pytest.raises(ValidationError, match="^store_head_changed$"):
        with _phase("claim_wait", messages.append):
            raise ValidationError("store_head_changed")
    assert messages[-1] == "AUDITOR-RUNNER-PHASE claim_wait failed store_head_changed"


def test_never_reports_unreviewed_exception_text(subtests):
    for error, code in (
        (ValidationError("private response text"), "validation_failed"),
        (RuntimeError("private credential text"), "unexpected_error"),
    ):
        with subtests.test(code=code):
            messages = []
            with pytest.raises(type(error)):
                with _phase("credential", messages.append):
                    raise error
            assert (
                messages
                == [
                    "AUDITOR-RUNNER-PHASE credential started",
                    "AUDITOR-RUNNER-PHASE credential failed " + code,
                ]
            )
