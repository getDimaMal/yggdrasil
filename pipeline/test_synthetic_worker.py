import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from git_checkpoint import git, CheckpointError
from synthetic_worker import execute, MockProvider, WorkerCheckpoint
from llm_providers import ProviderError

class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.remote=self.root/"remote.git"
        self.remote.mkdir()
        git(self.remote,"init","--bare","--object-format=sha256")
        self.provider=MockProvider()
    def tearDown(self):
        self.tmp.cleanup()
    def call(self,dirname,**kwargs):
        return execute(self.root/dirname,str(self.remote),self.provider,"mock",**kwargs)
    def test_reserve_before_call_and_replay(self):
        complete=self.provider.complete
        def check(body,key):
            cp=WorkerCheckpoint(self.root/"observe",str(self.remote),self.provider)
            try:
                self.assertEqual(cp.journal.snapshot()["attempts"][0]["state"],"leased")
            finally:
                cp.close()
            return complete(body,key)
        with patch.object(self.provider,"complete",side_effect=check) as mocked:
            first=self.call("first",initialize=True)
            second=self.call("second")
            self.assertEqual(mocked.call_count,1)
        self.assertEqual(first["state"],"provisional")
        self.assertEqual(second["provider_calls"],0)
        self.assertTrue(second["skipped_existing"])
        self.assertTrue(second["expected_relation_match"])
    def test_precommit_failure_never_calls_provider(self):
        with patch.object(WorkerCheckpoint,"publish",side_effect=CheckpointError("failed")), \
             patch.object(self.provider,"complete") as mocked:
            with self.assertRaises(CheckpointError):
                self.call("first",initialize=True)
            mocked.assert_not_called()
    def test_postcommit_failure_preserves_lease(self):
        publish=WorkerCheckpoint.publish
        def failing(cp,message):
            if message.startswith("Record"):
                raise CheckpointError("failed")
            return publish(cp,message)
        with patch.object(WorkerCheckpoint,"publish",failing):
            with self.assertRaises(CheckpointError):
                self.call("first",initialize=True)
        with patch.object(self.provider,"complete") as mocked:
            restored=self.call("second")
            mocked.assert_not_called()
        self.assertEqual(restored["state"],"leased")
    def test_quota_failure_stops_and_persists(self):
        with patch.object(self.provider,"complete",side_effect=ProviderError("quota_pause_429")) as mocked:
            first=self.call("first",initialize=True)
            second=self.call("second")
            self.assertEqual(mocked.call_count,1)
        self.assertEqual(first["state"],"quota_pause")
        self.assertEqual(second["state"],"quota_pause")
    def test_transport_unknown_never_replayed(self):
        with patch.object(self.provider,"complete",side_effect=ProviderError("transport_unknown_outcome")) as mocked:
            first=self.call("first",initialize=True)
            second=self.call("second")
            self.assertEqual(mocked.call_count,1)
        self.assertEqual(first["state"],"unknown_outcome")
        self.assertEqual(second["provider_calls"],0)
    def test_verify_missing_state_fails_without_call(self):
        with patch.object(self.provider,"complete") as mocked:
            with self.assertRaises(CheckpointError):
                self.call("first",verify_only=True)
            mocked.assert_not_called()

if __name__=="__main__":
    unittest.main()
