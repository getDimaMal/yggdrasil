import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from review_academic_reservation import reserve_frozen_local, _fixture_store
from review_adapters import ValidationError
from review_git_store import GitReservationStore, GENESIS
from review_journal import initial

class AcademicReservationTests(unittest.TestCase):
    def test_production_remote_rejected_before_plan_or_io(self):
        store = GitReservationStore()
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
