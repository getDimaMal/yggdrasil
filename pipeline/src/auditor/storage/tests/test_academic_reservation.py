import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from auditor.tests.rehearsal import reserve_frozen_local
from auditor.tests.fixtures import _fixture_store
from auditor.models.integrity import ValidationError
from auditor.tests.fixtures import GitJournal, GENESIS, REMOTE
from auditor.tests.rehearsal import AcademicFixtureStore
from auditor.tests.fixtures import pilot_store
from auditor.models.journal import initial_state

class AcademicReservationTests(unittest.TestCase):
    def test_production_remote_rejected_before_plan_or_io(self):
        store = pilot_store()
        with patch.object(store, "reserve", side_effect=AssertionError("remote write")):
            with self.assertRaisesRegex(ValidationError, "academic_reservation_local_only"):
                reserve_frozen_local(store, {}, [], expected_head=GENESIS)

    def test_low_level_rehearsal_operations_cannot_write_remote(self):
        store = pilot_store()
        with patch.object(store, "_load", side_effect=AssertionError("remote read")):
            with self.assertRaisesRegex(ValidationError, "store_reservation_local_only"):
                store.reserve({}, [], expected_head=GENESIS, publication_approved=True)
            with self.assertRaisesRegex(ValidationError, "store_claim_local_only"):
                store.claim(plan={}, prepared=[], reservation_commit=GENESIS,
                    activation_sha="b"*64, event={}, publication_approved=True)

    def test_empty_local_genesis_and_invalid_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/"journal.git"
            root.mkdir()
            store = _fixture_store(root)
            self.assertEqual(store.read(), (store.genesis, initial_state()))
            plan = dict(activation_id="fixture", approval_ref="fixture", rights_ref="fixture",
                        revision="a"*64, expires_at="2099-01-01T00:00:00+00:00")
            with self.assertRaisesRegex(ValidationError, "academic_request_set"):
                reserve_frozen_local(store, plan, [], expected_head=store.genesis)
            self.assertEqual(store.read(), (store.genesis, initial_state()))

    def test_claim_rejects_production_before_io(self):
        from auditor.tests.rehearsal import claim_frozen_local
        store=pilot_store()
        with patch.object(store,"_load",side_effect=AssertionError("remote read")):
            with self.assertRaisesRegex(ValidationError,"academic_claim_local_only"):
                claim_frozen_local(store,plan={},prepared=[],config=b"",env={},
                    raw_event={},head="a"*64,parents=[],message="",changes=[])


class AcademicReceiptTests(unittest.TestCase):
    def test_production_remote_rejected(self):
        with self.assertRaisesRegex(ValidationError,"academic_publication_local_only"):
            AcademicFixtureStore(remote=REMOTE,genesis=GENESIS)
