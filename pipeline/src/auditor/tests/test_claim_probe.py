import copy
import unittest

from auditor.models.contracts import ValidationError
from auditor.tests.support.claim_probe import verify_claim
from auditor.storages.store import GitReservationStore
from auditor.tests.support.deployment import pilot_store
import auditor.tests.test_claim as fixture

class DurableProbeTests(unittest.TestCase):
    setUp = fixture.ClaimTests.setUp
    git = fixture.ClaimTests.git
    commit = fixture.ClaimTests.commit
    plan = fixture.ClaimTests.plan
    setup_reservation = fixture.ClaimTests.setup_reservation

    def args(self):
        a=self.setup_reservation()
        claim=self.store.claim(**a)
        context={"revision":a["activation_sha"],"run_id":a["event"]["run_id"]}
        return dict(plan=a["plan"],prepared=a["prepared"],
            reservation=a["reservation_commit"],context=context,event=a["event"],
            snapshot=self.store.read()),claim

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
