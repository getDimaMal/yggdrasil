"""Shared local SHA-256 journal and claim fixture; never uses a remote API."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import tempfile

from auditor.tests.support.experiment import prepare_synthetic
from auditor.models.integrity import encode
from auditor.tests.support.experiment import make_plan
from auditor.models.reservation import initial
from auditor.tests.support.deployment import REF, REPOSITORY, BRANCH, ACTOR, activation_message
from auditor.tests.support.deployment import pilot_store


class JournalFixture:
    def __init__(self, add_cleanup):
        self.tmp = tempfile.TemporaryDirectory()
        add_cleanup(self.tmp.cleanup)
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

    def setup_reservation(self):
        plan = self.plan()
        r = self.store.reserve(plan,[self.p],expected_head=self.genesis,
                               publication_approved=True)
        head = r["reservation_commit"]
        event = dict(repository=REPOSITORY,ref=BRANCH,actor=ACTOR,event_name="push",
                     run_attempt=1,before=plan["revision"],after="b"*64,run_id="123",
                     message=activation_message(plan,head))
        return dict(plan=plan,prepared=[self.p],reservation_commit=head,
                    activation_sha="b"*64,event=event,publication_approved=True)

