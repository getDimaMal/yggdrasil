import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from git_checkpoint import git, CheckpointError
from attempt_journal import QueueError
from synthetic_queue import MockProvider
from queue_control import control, dispatch, ControlledCheckpoint, replay
from llm_providers import ProviderError

class ControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.remote=self.root/"remote.git"
        self.remote.mkdir()
        git(self.remote,"init","--bare","--object-format=sha256")
        self.i=0
        self.provider=MockProvider()
    def tearDown(self):
        self.tmp.cleanup()
    def path(self):
        self.i+=1
        return self.root/str(self.i)
    def cmd(self,action,**kw):
        return control(self.path(),str(self.remote),action,"test-actor",**kw)
    def run_batch(self,**kw):
        return dispatch(self.path(),str(self.remote),self.provider,**kw)
    def start(self):
        self.cmd("pause",initialize=True)
        self.cmd("resume")
    def snapshot(self):
        cp=ControlledCheckpoint(self.path(),str(self.remote),self.provider)
        try:
            return cp.journal.snapshot()
        finally:
            cp.close()
    def test_pause_resume_cross_restart(self):
        self.cmd("pause",initialize=True)
        with patch.object(self.provider,"complete",wraps=self.provider.complete) as m:
            self.assertEqual(self.run_batch()["status"],"paused_operator")
            m.assert_not_called()
            self.cmd("resume")
            self.assertEqual(self.run_batch(limit=1)["completed"],1)
            self.cmd("pause")
            self.assertEqual(self.run_batch()["mock_calls"],0)
            self.cmd("resume")
            self.assertEqual(self.run_batch()["status"],"completed")
            self.assertEqual(m.call_count,3)
        self.assertEqual(self.cmd("status")["control_events"],4)
    def test_resume_cannot_clear_unknown(self):
        self.start()
        with patch.object(self.provider,"complete",side_effect=ProviderError("transport_unknown_outcome")):
            self.run_batch()
        self.cmd("pause")
        self.cmd("resume")
        self.assertEqual(self.run_batch()["status"],"paused_unresolved")
    def test_abandon_preserves_attempt_and_never_replays(self):
        self.start()
        with patch.object(self.provider,"complete",side_effect=ProviderError("transport_unknown_outcome")):
            self.run_batch()
        before=self.snapshot()["attempts"][0]
        self.cmd("abandon",target=before["attempt_id"])
        result=self.run_batch()
        self.assertEqual(result["status"],"completed_with_abandoned")
        self.assertEqual(result["mock_calls"],2)
        after=self.snapshot()["attempts"]
        self.assertIn(before,after)
        self.assertEqual(len(after),3)
        self.assertEqual(self.cmd("status")["abandoned"],1)
        self.assertEqual(self.run_batch()["mock_calls"],0)
    def test_ack_exact_current_quota_observation(self):
        self.start()
        original=self.provider.complete
        def depleted(body,key):
            decision,meta=original(body,key)
            meta["quota_headers"]["x-ratelimit-remaining-tokens"]=0
            return decision,meta
        with patch.object(self.provider,"complete",side_effect=depleted):
            self.assertEqual(self.run_batch()["status"],"paused_provider_quota")
        attempt=self.snapshot()["attempts"][0]["attempt_id"]
        with self.assertRaisesRegex(QueueError,"quota_not_currently_binding"):
            self.cmd("ack_quota",target="wrong")
        self.cmd("ack_quota",target=attempt)
        self.assertEqual(self.run_batch()["status"],"completed")
    def test_reject_duplicate_control(self):
        self.cmd("pause",initialize=True)
        with self.assertRaisesRegex(CheckpointError,"invalid_control_transition"):
            self.cmd("pause")
        self.assertEqual(self.cmd("status")["control_events"],1)
    def test_status_does_not_mutate(self):
        self.start()
        before=self.snapshot()
        self.cmd("status")
        self.assertEqual(before,self.snapshot())
    def test_tampered_control_chain_rejected(self):
        self.start()
        s=self.snapshot()
        s["controls"][0]["actor"]="changed"
        with self.assertRaisesRegex(CheckpointError,"invalid_control_chain"):
            replay(s["controls"],s["attempts"])
    def test_abandon_provisional_rejected(self):
        self.start()
        self.run_batch(limit=1)
        with self.assertRaisesRegex(CheckpointError,"attempt_not_abandonable"):
            self.cmd("abandon",target=self.snapshot()["attempts"][0]["attempt_id"])
    def test_orphan_lease_not_abandonable(self):
        self.start()
        cp=ControlledCheckpoint(self.path(),str(self.remote),self.provider)
        try:
            from synthetic_queue import now
            t=next(iter(cp.tasks.values()))
            attempt=cp.journal.reserve(**t["identity"],token_reservation=t["reservation"],now=now())
            cp.publish("Simulate orphan lease")
        finally:
            cp.close()
        with self.assertRaisesRegex(CheckpointError,"invalid_control_target"):
            self.cmd("abandon",target=attempt)
        self.assertEqual(self.run_batch()["status"],"paused_unresolved")

if __name__=="__main__":
    unittest.main()
