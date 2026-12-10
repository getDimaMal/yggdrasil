from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import tempfile
import unittest

from auditor.protocols.wa_va_multi_agent_v1 import prepare_synthetic
from auditor.models.contracts import ValidationError
from auditor.models.integrity import encode
from auditor.services.planning import make_plan
from auditor.models.reservation import initial
from auditor.tests.support.deployment import GitReservationStore, REF
from auditor.tests.support.deployment import pilot_store

class GitStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.remote = Path(self.tmp.name)/"journal.git"
        self.remote.mkdir()
        self.git("init","--bare","--object-format=sha256")
        self.genesis = self.commit(initial())
        self.git("update-ref",REF,self.genesis)
        self.store = pilot_store(remote=self.remote,genesis=self.genesis)
        self.p = prepare_synthetic("groq")
    def git(self,*args,data=None):
        return subprocess.run(["git","-C",str(self.remote),"-c","user.name=fixture",
            "-c","user.email=fixture@example.invalid",*args],input=data,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True).stdout.decode().strip()
    def commit(self,state,parent=None):
        blob=self.git("hash-object","-w","--stdin",data=encode(state))
        tree=self.git("mktree",data=("100644 blob "+blob+"\treservations.json\n").encode())
        return self.git("commit-tree",tree,* (["-p",parent] if parent else []),"-m","fixture")
    def plan(self,activation="a"):
        return make_plan(activation_id=activation,approval_ref="fixture",revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=[self.p],reservations={self.p.identity["request_sha256"]:10000},
            provider_budgets={"groq":{"requests":1,"tokens":10000}},rights_ref="fixture")
    def reserve(self,head,activation="a",approved=True):
        return self.store.reserve(self.plan(activation),[self.p],
                                  expected_head=head,publication_approved=approved)
    def test_persistence_and_replay_across_controllers(self):
        h,s=self.store.read()
        self.assertEqual((h,s),(self.genesis,initial()))
        receipt=self.reserve(h)
        other=pilot_store(remote=self.remote,genesis=self.genesis)
        new,state=other.read()
        self.assertEqual(new,receipt["reservation_commit"])
        self.assertEqual(len(state["batches"]),1)
        with self.assertRaisesRegex(ValidationError,"cross_activation_duplicate"):
            other.reserve(self.plan("b"),[self.p],expected_head=new,publication_approved=True)
    def test_stale_head_and_missing_publication_approval(self):
        with self.assertRaisesRegex(ValidationError,"publication_approval"):
            self.reserve(self.genesis,approved=False)
        self.reserve(self.genesis)
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            self.reserve(self.genesis,"b")
    def test_deleted_ref_never_reinitialized(self):
        self.git("update-ref","-d",REF)
        with self.assertRaises(ValidationError):
            self.store.read()
        with self.assertRaises(ValidationError):
            self.reserve(self.genesis)
    def test_nonappend_history_rejected(self):
        first=self.reserve(self.genesis)["reservation_commit"]
        reset=self.commit(initial(),first)
        self.git("update-ref",REF,reset,first)
        with self.assertRaisesRegex(ValidationError,"journal_not_append_only"):
            self.store.read()
    def test_racing_write_rejected_by_actual_git_lease(self):
        original=self.store._git
        winner=self.commit(initial(),self.genesis)
        def race(directory,*args,**kwargs):
            if args[0]=="push":
                self.git("update-ref",REF,winner,self.genesis)
            return original(directory,*args,**kwargs)
        self.store._git=race
        with self.assertRaisesRegex(ValidationError,"git_operation_rejected"):
            self.reserve(self.genesis)
        self.assertEqual(self.git("rev-parse",REF),winner)
