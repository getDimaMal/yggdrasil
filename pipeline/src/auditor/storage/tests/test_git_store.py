from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import tempfile
import unittest

from auditor.tests.fixtures import prepare_synthetic
from auditor.models.integrity import ValidationError
from auditor.models.integrity import encode
from auditor.tests.fixtures import build_plan
from auditor.models.journal import initial_state
from auditor.tests.fixtures import GitJournal, REF
from auditor.tests.fixtures import pilot_store

from auditor.tests.fixtures import JournalFixture

class GitStoreTests(unittest.TestCase):
    def setUp(self):
        self.fixture = JournalFixture(self.addCleanup)

    def test_git_subprocess_uses_reviewed_timeout(self):
        from unittest.mock import patch
        from auditor.storage.journal import GitJournal
        config = replace(self.fixture.store.configuration, git_timeout_seconds=17)
        store = GitJournal(checks=self.fixture.store.checks, configuration=config)
        with patch("auditor.storage.journal.subprocess.run",
                   return_value=subprocess.CompletedProcess([], 0, stdout=b"ok", stderr=b"")) as run:
            self.assertEqual(store._run_git(self.fixture.remote, "status"), b"ok")
            self.assertEqual(run.call_args.kwargs["timeout"], 17)
        with patch("auditor.storage.journal.subprocess.run",
                   side_effect=subprocess.TimeoutExpired("git", 17)):
            with self.assertRaisesRegex(ValidationError, "git_operation_unknown"):
                store._run_git(self.fixture.remote, "status")

    def test_persistence_and_replay_across_controllers(self):
        h,s=self.fixture.store.read()
        self.assertEqual((h,s),(self.fixture.genesis,initial_state()))
        receipt=self.fixture.reserve(h)
        other=pilot_store(remote=self.fixture.remote,genesis=self.fixture.genesis)
        new,state=other.read()
        self.assertEqual(new,receipt["reservation_commit"])
        self.assertEqual(len(state["batches"]),1)
        with self.assertRaisesRegex(ValidationError,"cross_activation_duplicate"):
            other.reserve(self.fixture.plan("b"),[self.fixture.p],expected_head=new,publication_approved=True)
    def test_stale_head_and_missing_publication_approval(self):
        with self.assertRaisesRegex(ValidationError,"publication_approval"):
            self.fixture.reserve(self.fixture.genesis,approved=False)
        self.fixture.reserve(self.fixture.genesis)
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            self.fixture.reserve(self.fixture.genesis,"b")
    def test_deleted_ref_never_reinitialized(self):
        self.fixture.git("update-ref","-d",REF)
        with self.assertRaises(ValidationError):
            self.fixture.store.read()
        with self.assertRaises(ValidationError):
            self.fixture.reserve(self.fixture.genesis)
    def test_nonappend_history_rejected(self):
        first=self.fixture.reserve(self.fixture.genesis)["reservation_commit"]
        reset=self.fixture.commit(initial_state(),first)
        self.fixture.git("update-ref",REF,reset,first)
        with self.assertRaisesRegex(ValidationError,"journal_not_append_only"):
            self.fixture.store.read()
    def test_racing_write_rejected_by_actual_git_lease(self):
        original=self.fixture.store._run_git
        winner=self.fixture.commit(initial_state(),self.fixture.genesis)
        def race(directory,*args,**kwargs):
            if args[0]=="push":
                self.fixture.git("update-ref",REF,winner,self.fixture.genesis)
            return original(directory,*args,**kwargs)
        self.fixture.store._run_git=race
        with self.assertRaisesRegex(ValidationError,"git_operation_rejected"):
            self.fixture.reserve(self.fixture.genesis)
        self.assertEqual(self.fixture.git("rev-parse",REF),winner)


    def test_unsupported_journal_schema_rejected_even_read_only(self):
        unsupported = {"schema": "unsupported-reservation-journal", "batches": []}
        old_genesis = self.fixture.commit(unsupported)
        self.fixture.git("update-ref", REF, old_genesis, self.fixture.genesis)
        ordinary = pilot_store(remote=self.fixture.remote, genesis=old_genesis)
        readonly = GitJournal(checks=ordinary.checks,
            configuration=replace(ordinary.configuration, read_only=True))
        for store in (ordinary, readonly):
            with self.assertRaisesRegex(ValidationError, "journal_schema"):
                store.read()
        with self.assertRaisesRegex(ValidationError, "store_probe_read_only"):
            readonly.close(expected_head=old_genesis, reason="interrupted", publication_approved=True)
        self.assertEqual(self.fixture.git("rev-parse", REF), old_genesis)
