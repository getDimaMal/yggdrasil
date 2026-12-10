import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from auditor.tests.support.academic_reservation import reserve_frozen_local, _fixture_store
from auditor.models.contracts import ValidationError
from auditor.tests.support.deployment import GitReservationStore, GENESIS, REMOTE
from auditor.tests.support.academic_publication import AcademicFixtureStore
from auditor.tests.support.deployment import pilot_store
from auditor.models.reservation import initial

class AcademicReservationTests(unittest.TestCase):
    def test_production_remote_rejected_before_plan_or_io(self):
        store = pilot_store()
        with patch.object(store, "reserve", side_effect=AssertionError("remote write")):
            with self.assertRaisesRegex(ValidationError, "academic_reservation_local_only"):
                reserve_frozen_local(store, {}, [], expected_head=GENESIS)

    def test_empty_local_genesis_and_invalid_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/"journal.git"
            root.mkdir()
            store = _fixture_store(root)
            self.assertEqual(store.read(), (store.genesis, initial()))
            plan = dict(activation_id="fixture", approval_ref="fixture", rights_ref="fixture",
                        revision="a"*64, expires_at="2099-01-01T00:00:00+00:00")
            with self.assertRaisesRegex(ValidationError, "academic_request_set"):
                reserve_frozen_local(store, plan, [], expected_head=store.genesis)
            self.assertEqual(store.read(), (store.genesis, initial()))

    def test_claim_rejects_production_before_io(self):
        from auditor.tests.support.academic_reservation import claim_frozen_local
        store=pilot_store()
        with patch.object(store,"_load",side_effect=AssertionError("remote read")):
            with self.assertRaisesRegex(ValidationError,"academic_claim_local_only"):
                claim_frozen_local(store,plan={},prepared=[],config=b"",env={},
                    raw_event={},head="a"*64,parents=[],message="",changes=[])


class AcademicReceiptTests(unittest.TestCase):
    def test_production_remote_rejected(self):
        with self.assertRaisesRegex(ValidationError,"academic_publication_local_only"):
            AcademicFixtureStore(remote=REMOTE,genesis=GENESIS)
