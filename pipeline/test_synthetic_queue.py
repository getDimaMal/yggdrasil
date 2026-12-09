import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from git_checkpoint import git, CheckpointError
from synthetic_queue import execute, MockProvider, QueueCheckpoint, manifest, MANIFEST_SHA
from attempt_journal import digest
from llm_providers import ProviderError

class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.remote=self.root/"remote.git"
        self.remote.mkdir()
        git(self.remote,"init","--bare","--object-format=sha256")
        self.provider=MockProvider()
    def tearDown(self):
        self.tmp.cleanup()
    def call(self,name,**kw):
        return execute(self.root/name,str(self.remote),self.provider,**kw)
    def test_manifest(self):
        self.assertEqual(MANIFEST_SHA,digest(manifest()))
        self.assertEqual(len({t["task_id"] for t in manifest()["tasks"]}),3)
    def test_bounded_batches_and_resume(self):
        with patch.object(self.provider,"complete",wraps=self.provider.complete) as mock:
            first=self.call("first",limit=2,initialize=True)
            second=self.call("second",limit=2)
            third=self.call("third")
            self.assertEqual(mock.call_count,3)
        self.assertEqual((first["completed"],first["pending"],first["status"]),(2,1,"batch_limit"))
        self.assertEqual((second["completed"],second["status"]),(3,"completed"))
        self.assertEqual(third["mock_calls"],0)
    def test_quota_pause_survives_restart(self):
        with patch.object(self.provider,"complete",side_effect=ProviderError("quota_pause_429")) as mock:
            first=self.call("first",initialize=True)
            second=self.call("second")
            self.assertEqual(mock.call_count,1)
        self.assertEqual(first["held"],1)
        self.assertEqual(second["status"],"paused_unresolved")
        self.assertEqual(second["pending"],2)
    def test_header_pause_survives_restart(self):
        original=self.provider.complete
        def depleted(body,key):
            decision,meta=original(body,key)
            meta["quota_headers"]["x-ratelimit-remaining-tokens"]=0
            return decision,meta
        with patch.object(self.provider,"complete",side_effect=depleted) as mock:
            first=self.call("first",initialize=True)
            second=self.call("second")
            self.assertEqual(mock.call_count,1)
        self.assertEqual(first["status"],"paused_provider_quota")
        self.assertEqual(second["status"],"paused_provider_quota")
    def test_unknown_outcome_holds_remaining_tasks(self):
        with patch.object(self.provider,"complete",side_effect=ProviderError("transport_unknown_outcome")) as mock:
            first=self.call("first",initialize=True)
            second=self.call("second")
            self.assertEqual(mock.call_count,1)
        self.assertEqual(second["status"],"paused_unresolved")
        self.assertEqual(first["held"],1)
    def test_read_only_never_calls(self):
        self.call("first",limit=1,initialize=True)
        with patch.object(self.provider,"complete") as mock:
            report=self.call("read",verify_only=True)
            mock.assert_not_called()
        self.assertEqual(report["pending"],2)
    def test_precommit_failure_no_calls(self):
        with patch.object(QueueCheckpoint,"publish",side_effect=CheckpointError("failed")), \
             patch.object(self.provider,"complete") as mock:
            with self.assertRaises(CheckpointError):
                self.call("first",initialize=True)
            mock.assert_not_called()
    def test_batch_limit_rejected(self):
        with self.assertRaisesRegex(ValueError,"batch_limit"):
            self.call("first",limit=3,initialize=True)

if __name__=="__main__":
    unittest.main()
