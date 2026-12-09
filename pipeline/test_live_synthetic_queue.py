import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from git_checkpoint import git, CheckpointError
from synthetic_queue import MockProvider
from live_synthetic_queue import run, LiveCheckpoint
from llm_providers import ProviderError

class TestProvider(MockProvider):
    name="groq"

class LiveQueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.remote=self.root/"remote.git"
        self.remote.mkdir()
        git(self.remote,"init","--bare","--object-format=sha256")
        self.provider=TestProvider()
        self.i=0
    def tearDown(self):
        self.tmp.cleanup()
    def call(self,**kw):
        self.i+=1
        return run(self.root/str(self.i),str(self.remote),provider=self.provider,
                   **kw)
    def test_three_calls_across_batches_and_restore(self):
        base=datetime(2026,12,9,12,tzinfo=timezone.utc)
        ticks=iter(base+timedelta(seconds=65*i) for i in range(30))
        with patch("synthetic_queue.now",side_effect=lambda:next(ticks)), \
             patch.object(self.provider,"complete",wraps=self.provider.complete) as m:
            a=self.call(key="fake",initialize=True)
            b=self.call(key="fake")
            c=self.call(verify_only=True)
            self.assertEqual(m.call_count,3)
        self.assertEqual((a["completed"],a["provider_calls"]),(2,2))
        self.assertEqual((b["status"],b["completed"],b["provider_calls"]),("completed",3,1))
        self.assertEqual((c["completed"],c["provider_calls"]),(3,0))
    def test_missing_headers_hold_queue(self):
        original=self.provider.complete
        def missing(body,key):
            decision,meta=original(body,key)
            meta.pop("quota_headers")
            return decision,meta
        with patch.object(self.provider,"complete",side_effect=missing) as m:
            a=self.call(key="fake",initialize=True)
            b=self.call(key="fake")
            self.assertEqual(m.call_count,1)
        self.assertEqual(a["status"],"paused_missing_quota_headers")
        self.assertEqual(b["status"],"paused_missing_quota_headers")
    def test_provider_quota_and_replay_block(self):
        with patch.object(self.provider,"complete",side_effect=ProviderError("quota_pause_429")) as m:
            a=self.call(key="fake",initialize=True)
            b=self.call(key="fake")
            self.assertEqual(m.call_count,1)
        self.assertEqual((a["status"],b["status"]),("paused_unresolved","paused_unresolved"))
    def test_missing_key_before_state_change(self):
        with patch.object(self.provider,"complete") as m:
            with self.assertRaisesRegex(ValueError,"missing_live_key"):
                self.call(initialize=True)
            m.assert_not_called()
        with self.assertRaisesRegex(CheckpointError,"state_branch_missing"):
            self.call(verify_only=True)
    def test_precommit_failure_no_request(self):
        with patch.object(LiveCheckpoint,"publish",side_effect=CheckpointError("fail")), \
             patch.object(self.provider,"complete") as m:
            with self.assertRaises(CheckpointError):
                self.call(key="fake",initialize=True)
            m.assert_not_called()
    def test_rolling_minute_cap(self):
        base=datetime(2026,12,9,12,tzinfo=timezone.utc)
        with patch("synthetic_queue.now",return_value=base), \
             patch.object(self.provider,"complete",wraps=self.provider.complete) as m:
            self.call(key="fake",initialize=True)
            b=self.call(key="fake")
            self.assertLessEqual(m.call_count,2)
        self.assertEqual(b["status"],"paused_local_quota")
    def test_mock_cannot_write_live_state(self):
        with self.assertRaisesRegex(ValueError,"checkpoint_provider_mismatch"):
            run(self.root/"bad",str(self.remote),key="fake",initialize=True,provider=MockProvider())

if __name__=="__main__":
    unittest.main()
