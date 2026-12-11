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
from auditor.tests.support.experiment import claim_batch, verify_extension

import copy
from auditor.tests.support.deployment import validate_gate
from auditor.models.integrity import require, utc
from auditor.tests.support.journal import JournalFixture

class ClaimTests(unittest.TestCase):
    def setUp(self):
        self.fixture = JournalFixture(self.addCleanup)

    def test_claim_is_permanent_across_controllers(self):
        a = self.fixture.setup_reservation()
        r = self.fixture.store.claim(**a)
        other = pilot_store(remote=self.fixture.remote,genesis=self.fixture.genesis)
        head,state = other.read()
        self.assertEqual(head,r["claim_commit"])
        self.assertEqual(state["batches"][-1]["claim"]["nonce"],r["claim_nonce"])
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            other.claim(**a)
        # A new run ID cannot consume the same reservation.
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            other.claim(**dict(a,event=dict(a["event"],run_id="124")))

    def test_two_controllers_race_actual_git_lease(self):
        a = self.fixture.setup_reservation()
        barrier = Barrier(2, timeout=10)
        def worker():
            store = pilot_store(remote=self.fixture.remote,genesis=self.fixture.genesis)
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
        self.assertEqual(self.fixture.store.read()[0],winners[0]["claim_commit"])

    def test_invalid_event_does_not_consume(self):
        a = self.fixture.setup_reservation()
        with self.assertRaisesRegex(ValidationError,"gate_event"):
            self.fixture.store.claim(**dict(a,event=dict(a["event"],run_attempt=2)))
        self.assertEqual(self.fixture.store.read()[0],a["reservation_commit"])

    def test_lost_acknowledgment_never_recovers_claim(self):
        a = self.fixture.setup_reservation()
        original = self.fixture.store._git
        def lost(directory,*args,**kwargs):
            value = original(directory,*args,**kwargs)
            if args[0] == "push":
                raise ValidationError("git_operation_unknown")
            return value
        self.fixture.store._git = lost
        with self.assertRaisesRegex(ValidationError,"git_operation_unknown"):
            self.fixture.store.claim(**a)
        other = pilot_store(remote=self.fixture.remote,genesis=self.fixture.genesis)
        self.assertIn("claim",other.read()[1]["batches"][-1])
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            other.claim(**a)

    def test_claim_history_cannot_be_rewritten(self):
        a = self.fixture.setup_reservation()
        before = self.fixture.store.read()[1]
        r = self.fixture.store.claim(**a)
        claimed = self.fixture.store.read()[1]
        with self.assertRaisesRegex(ValidationError,"claim_already_consumed"):
            claim_batch(claimed,binding={k:r[k] for k in ("run_id","activation_sha",
                        "reservation_commit","plan_sha256")},nonce="f"*64)
        with self.assertRaisesRegex(ValidationError,"claim_parent_binding"):
            verify_extension(before,claimed,previous_commit="f"*64)
        reset = self.fixture.commit(before,r["claim_commit"])
        self.fixture.git("update-ref",REF,reset,r["claim_commit"])
        with self.assertRaisesRegex(ValidationError,"journal_not_append_only"):
            self.fixture.store.read()

    def test_publication_requires_approval(self):
        a = self.fixture.setup_reservation()
        with self.assertRaisesRegex(ValidationError,"publication_approval"):
            self.fixture.store.claim(**dict(a,publication_approved=False))
        self.assertEqual(self.fixture.store.read()[0],a["reservation_commit"])


def verify_claim(plan, prepared, reservation, context, event, snapshot):
    head,state = snapshot
    require(len(state["batches"]) == 1,"probe_batch")
    batch = state["batches"][0]
    require("claim" in batch,"probe_claim_missing")
    claim = batch["claim"]
    prior = copy.deepcopy(state)
    del prior["batches"][0]["claim"]
    binding = validate_gate(plan,prepared,(reservation,prior),reservation,
                            context["revision"],event)
    require(head != reservation and claim["reservation_commit"] == reservation
            and claim["activation_sha"] == context["revision"]
            and claim["run_id"] == context["run_id"],"probe_claim_binding")
    require(utc(claim["claimed_at"]) <= datetime.now(timezone.utc) < utc(plan["expires_at"]),
            "probe_expiry")
    return {**binding,"claim_commit":head}


class DurableProbeTests(unittest.TestCase):
    def setUp(self):
        self.fixture = JournalFixture(self.addCleanup)

    def args(self):
        a=self.fixture.setup_reservation()
        claim=self.fixture.store.claim(**a)
        context={"revision":a["activation_sha"],"run_id":a["event"]["run_id"]}
        return dict(plan=a["plan"],prepared=a["prepared"],
            reservation=a["reservation_commit"],context=context,event=a["event"],
            snapshot=self.fixture.store.read()),claim

    def test_verified_durable_claim(self):
        a,claim=self.args()
        self.assertEqual(verify_claim(**a)["claim_commit"],claim["claim_commit"])

    def test_wrong_runner_or_reservation_rejected(self):
        a,_=self.args()
        for changes in (dict(context=dict(a["context"],run_id="124")),
                        dict(reservation="d"*64)):
            with self.assertRaises(ValidationError):
                verify_claim(**{**a,**changes})
        head,state=a["snapshot"]
        invalid=copy.deepcopy(state)
        del invalid["batches"][0]["claim"]
        with self.assertRaisesRegex(ValidationError,"probe_claim_missing"):
            verify_claim(**{**a,"snapshot":(head,invalid)})

    def test_probe_store_cannot_write(self):
        p=pilot_store(probe=True)
        with self.assertRaisesRegex(ValidationError,"store_probe_read_only"):
            p.reserve({},[],expected_head="a"*64,publication_approved=True)
        with self.assertRaisesRegex(ValidationError,"store_probe_read_only"):
            p.claim(plan={},prepared=[],reservation_commit="a"*64,
                    activation_sha="b"*64,event={},publication_approved=True)
