import tempfile
import unittest
from pathlib import Path

from checkpoint_demo import params, run
from git_checkpoint import GitCheckpoint, CheckpointError, git

class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.remote=self.root/"remote.git"
        self.remote.mkdir()
        git(self.remote,"init","--bare","--object-format=sha256")
    def tearDown(self):
        self.tmp.cleanup()
    def test_three_fresh_checkouts(self):
        for stage in ("reserve","recover","verify"):
            report=run(stage,self.root/stage,str(self.remote),"123")
        self.assertEqual(report["duplicates_blocked"],3)
        self.assertEqual(report["provider_calls"],0)
    def test_stale_writer_rejected(self):
        initial=GitCheckpoint(self.root/"initial",str(self.remote),allow_initialize=True)
        initial.journal.reserve(**params("123","first"))
        initial.publish("initial")
        a=GitCheckpoint(self.root/"a",str(self.remote))
        b=GitCheckpoint(self.root/"b",str(self.remote))
        a.journal.reserve(**params("123","a"))
        b.journal.reserve(**params("123","b"))
        a.publish("winner")
        with self.assertRaisesRegex(CheckpointError,"git_failed_push"):
            b.publish("stale")
        current=GitCheckpoint(self.root/"current",str(self.remote))
        try:
            ids={r["task_id"] for r in current.journal.snapshot()["attempts"]}
            self.assertEqual(ids,{"synthetic-checkpoint:123:first","synthetic-checkpoint:123:a"})
        finally:
            current.close()
    def test_non_synthetic_rejected(self):
        cp=GitCheckpoint(self.root/"invalid",str(self.remote),allow_initialize=True)
        try:
            cp.journal.reserve(**dict(params("123","a"),provider="groq"))
            with self.assertRaisesRegex(CheckpointError,"non_synthetic"):
                cp.publish("invalid")
        finally:
            cp.close()
    def test_no_implicit_initialization(self):
        with self.assertRaisesRegex(CheckpointError,"state_branch_missing"):
            GitCheckpoint(self.root/"missing",str(self.remote))

if __name__=="__main__":
    unittest.main()
