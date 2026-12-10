"""Local Git claims: no external API or real workflow execution."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
import unittest

from auditor.models.contracts import ValidationError
from auditor.tests.support.deployment import REPOSITORY, BRANCH, ACTOR, activation_message
from auditor.tests.support.deployment import GitReservationStore, REF
from auditor.tests.support.deployment import pilot_store
from auditor.services.planning import claim_batch, verify_extension
import auditor.tests.test_git_store as fixtures

class ClaimTests(unittest.TestCase):
    # Reuse the bare-repo fixture without inheriting its test methods.
    setUp = fixtures.GitStoreTests.setUp
    git = fixtures.GitStoreTests.git
    commit = fixtures.GitStoreTests.commit
    plan = fixtures.GitStoreTests.plan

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

    def test_claim_is_permanent_across_controllers(self):
        a = self.setup_reservation()
        r = self.store.claim(**a)
        other = pilot_store(remote=self.remote,genesis=self.genesis)
        head,state = other.read()
        self.assertEqual(head,r["claim_commit"])
        self.assertEqual(state["batches"][-1]["claim"]["nonce"],r["claim_nonce"])
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            other.claim(**a)
        # A new run ID cannot consume the same reservation.
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            other.claim(**dict(a,event=dict(a["event"],run_id="124")))

    def test_two_controllers_race_actual_git_lease(self):
        a = self.setup_reservation()
        barrier = Barrier(2, timeout=10)
        def worker():
            store = pilot_store(remote=self.remote,genesis=self.genesis)
            original = store._git
            def sync(directory,*args,**kwargs):
                if args[0] == "push":
                    barrier.wait()
                return original(directory,*args,**kwargs)
            store._git = sync
            try:
                return store.claim(**a)
            except ValidationError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _:worker(),range(2)))
        winners = [x for x in outcomes if x is not None]
        self.assertEqual(len(winners),1)
        self.assertEqual(self.store.read()[0],winners[0]["claim_commit"])

    def test_invalid_event_does_not_consume(self):
        a = self.setup_reservation()
        with self.assertRaisesRegex(ValidationError,"gate_event"):
            self.store.claim(**dict(a,event=dict(a["event"],run_attempt=2)))
        self.assertEqual(self.store.read()[0],a["reservation_commit"])

    def test_lost_acknowledgment_never_recovers_claim(self):
        a = self.setup_reservation()
        original = self.store._git
        def lost(directory,*args,**kwargs):
            value = original(directory,*args,**kwargs)
            if args[0] == "push":
                raise ValidationError("git_operation_unknown")
            return value
        self.store._git = lost
        with self.assertRaisesRegex(ValidationError,"git_operation_unknown"):
            self.store.claim(**a)
        other = pilot_store(remote=self.remote,genesis=self.genesis)
        self.assertIn("claim",other.read()[1]["batches"][-1])
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            other.claim(**a)

    def test_claim_history_cannot_be_rewritten(self):
        a = self.setup_reservation()
        before = self.store.read()[1]
        r = self.store.claim(**a)
        claimed = self.store.read()[1]
        with self.assertRaisesRegex(ValidationError,"claim_already_consumed"):
            claim_batch(claimed,binding={k:r[k] for k in ("run_id","activation_sha",
                        "reservation_commit","plan_sha256")},nonce="f"*64)
        with self.assertRaisesRegex(ValidationError,"claim_parent_binding"):
            verify_extension(before,claimed,previous_commit="f"*64)
        reset = self.commit(before,r["claim_commit"])
        self.git("update-ref",REF,reset,r["claim_commit"])
        with self.assertRaisesRegex(ValidationError,"journal_not_append_only"):
            self.store.read()

    def test_publication_requires_approval(self):
        a = self.setup_reservation()
        with self.assertRaisesRegex(ValidationError,"publication_approval"):
            self.store.claim(**dict(a,publication_approved=False))
        self.assertEqual(self.store.read()[0],a["reservation_commit"])
