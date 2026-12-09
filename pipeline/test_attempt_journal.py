import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from attempt_journal import Journal, QueueError

NOW = datetime(2026,12,9,12,tzinfo=timezone.utc)

def params(task="a",**overrides):
    return dict(dict(task_id=task,source_sha256="source",protocol="v1",
                provider="groq",model="model",request_sha256="request",
                token_reservation=100,now=NOW),**overrides)

class JournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"state.sqlite"
        self.j=Journal(self.path)
    def tearDown(self):
        self.j.close()
        self.tmp.cleanup()
    def reopen(self):
        self.j.close()
        self.j=Journal(self.path)
    def test_reserved_before_call_and_restart(self):
        a=self.j.reserve(**params())
        self.reopen()
        self.assertEqual(self.j.snapshot()["attempts"][0]["state"],"leased")
        with self.assertRaisesRegex(QueueError,"already_recorded_leased"):
            self.j.reserve(**params())
        self.j.finish(a,state="provisional",now=NOW,result={"relation":"equivalent"},actual_tokens=80)
        self.reopen()
        self.assertEqual(self.j.snapshot()["attempts"][0]["result"],{"relation":"equivalent"})
        with self.assertRaisesRegex(QueueError,"already_recorded_provisional"):
            self.j.reserve(**params())
    def test_unknown_blocks_changed_configuration(self):
        a=self.j.reserve(**params())
        self.j.finish(a,state="unknown_outcome",now=NOW,error_code="timeout")
        with self.assertRaisesRegex(QueueError,"unresolved_previous_attempt"):
            self.j.reserve(**params(request_sha256="new"))
    def test_quota_reservations(self):
        self.j.reserve(**params(max_minute_calls=1))
        with self.assertRaisesRegex(QueueError,"quota_pause"):
            self.j.reserve(**params("b",max_minute_calls=1))
        self.j.reserve(**params("b",max_minute_calls=1,now=NOW+timedelta(seconds=61)))
    def test_actual_usage_above_reservation(self):
        a=self.j.reserve(**params())
        self.j.finish(a,state="provisional",now=NOW,result={},actual_tokens=200)
        with self.assertRaisesRegex(QueueError,"quota_pause"):
            self.j.reserve(**params("b",max_daily_tokens=250))
    def test_no_overwrite(self):
        a=self.j.reserve(**params())
        self.j.finish(a,state="failed_terminal",now=NOW,error_code="invalid_schema")
        with self.assertRaisesRegex(QueueError,"not_leased"):
            self.j.finish(a,state="provisional",now=NOW,result={},actual_tokens=50)
    def test_two_connections(self):
        second=Journal(self.path)
        try:
            self.j.reserve(**params())
            with self.assertRaisesRegex(QueueError,"already_recorded_leased"):
                second.reserve(**params())
        finally:
            second.close()
    def test_quota_failed_reservation_not_inserted(self):
        with self.assertRaisesRegex(QueueError,"quota_pause"):
            self.j.reserve(**params(max_daily_tokens=99))
        self.assertEqual(self.j.snapshot()["attempts"],[])
    def test_provider_isolation(self):
        self.j.reserve(**params())
        self.j.reserve(**params(provider="other",max_minute_calls=1))
        self.assertEqual(len(self.j.snapshot()["attempts"]),2)
    def test_utc_day_boundary(self):
        self.j.reserve(**params(max_daily_calls=1))
        self.j.reserve(**params("b",max_daily_calls=1,now=NOW+timedelta(days=1)))

if __name__=="__main__":
    unittest.main()
