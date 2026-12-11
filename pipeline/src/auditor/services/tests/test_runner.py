import unittest
from types import SimpleNamespace
from auditor.models.infrastructure import RuntimePolicy
from auditor.models.infrastructure import TransportPolicy
from auditor.models.integrity import ValidationError
from auditor.services.runner import wait_for_claim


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
                    wait_for_claim(SimpleNamespace(read=read), before, {},
                        identity=None, experiment=None, runtime=RuntimePolicy(wait, poll, TransportPolicy(10, 60), 30),
                        clock=clock, sleep=sleep)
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
            wait_for_claim(SimpleNamespace(read=read), ("old", {}), {},
                identity=None, experiment=None, runtime=RuntimePolicy(7, 3, TransportPolicy(10, 60), 30),
                clock=lambda: now, sleep=lambda _: self.fail("unexpected sleep"))
