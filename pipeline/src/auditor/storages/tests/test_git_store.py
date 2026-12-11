from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import tempfile
import unittest

from auditor.tests.fixtures import prepare_synthetic
from auditor.models.contracts import ValidationError
from auditor.models.integrity import encode
from auditor.tests.fixtures import make_plan
from auditor.models.reservation import initial
from auditor.tests.fixtures import GitReservationStore, REF
from auditor.tests.fixtures import pilot_store

from auditor.tests.fixtures import JournalFixture

class GitStoreTests(unittest.TestCase):
    def setUp(self):
        self.fixture = JournalFixture(self.addCleanup)

    def test_persistence_and_replay_across_controllers(self):
        h,s=self.fixture.store.read()
        self.assertEqual((h,s),(self.fixture.genesis,initial()))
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
        reset=self.fixture.commit(initial(),first)
        self.fixture.git("update-ref",REF,reset,first)
        with self.assertRaisesRegex(ValidationError,"journal_not_append_only"):
            self.fixture.store.read()
    def test_racing_write_rejected_by_actual_git_lease(self):
        original=self.fixture.store._git
        winner=self.fixture.commit(initial(),self.fixture.genesis)
        def race(directory,*args,**kwargs):
            if args[0]=="push":
                self.fixture.git("update-ref",REF,winner,self.fixture.genesis)
            return original(directory,*args,**kwargs)
        self.fixture.store._git=race
        with self.assertRaisesRegex(ValidationError,"git_operation_rejected"):
            self.fixture.reserve(self.fixture.genesis)
        self.assertEqual(self.fixture.git("rev-parse",REF),winner)


    def test_historical_journal_is_explicitly_read_only_and_cannot_mix_formats(self):
        from auditor.models.reservation import decode_historical_journal
        legacy = {"schema": "yggdrasil-cross-run-reservations-v1", "batches": []}
        old_genesis = self.fixture.commit(legacy)
        self.fixture.git("update-ref", REF, old_genesis, self.fixture.genesis)
        ordinary = pilot_store(remote=self.fixture.remote, genesis=old_genesis)
        with self.assertRaisesRegex(ValidationError, "journal_schema"):
            ordinary.read()
        with self.assertRaisesRegex(ValidationError, "historical_journal_read_only"):
            replace(ordinary.configuration, historical_journal=True)
        archived = GitReservationStore(checks=ordinary.checks,
            configuration=replace(ordinary.configuration, read_only=True, historical_journal=True))
        self.assertEqual(archived.read(), (old_genesis, initial()))
        self.assertEqual(decode_historical_journal(legacy), initial())
        with self.assertRaisesRegex(ValidationError, "store_probe_read_only"):
            archived.close(expected_head=old_genesis, reason="interrupted", publication_approved=True)
        self.assertEqual(self.fixture.git("rev-parse", REF), old_genesis)
        mixed = self.fixture.commit(initial(), old_genesis)
        self.fixture.git("update-ref", REF, mixed, old_genesis)
        with self.assertRaisesRegex(ValidationError, "historical_journal_schema"):
            archived.read()
