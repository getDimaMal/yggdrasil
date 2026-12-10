import copy
from pathlib import Path
import unittest

from auditor.models.contracts import ValidationError
from auditor.models.integrity import encode
from auditor.tests.support.deployment import GitReservationStore, REF
from auditor.tests.support.deployment import pilot_store
from auditor.tests.support.controller import run_local_mock
from auditor.tests.test_adapters import envelope
import auditor.tests.test_claim as fixture

class ResultStoreTests(unittest.TestCase):
    setUp=fixture.ClaimTests.setUp
    git=fixture.ClaimTests.git
    commit=fixture.ClaimTests.commit
    plan=fixture.ClaimTests.plan
    setup_reservation=fixture.ClaimTests.setup_reservation

    def execute(self,callback=None):
        a=self.setup_reservation()
        del a["publication_approved"]
        r=run_local_mock(**a,store=self.store,
            ledger_path=Path(self.tmp.name)/"result.sqlite3",
            mock_transport=callback or (lambda p:encode(envelope(p))))
        return r

    def finalize(self,r):
        return self.store.finalize_mock(r,expected_head=r["binding"]["claim_commit"])

    def test_atomic_bundle_and_receipt_persist(self):
        r=self.execute()
        receipt=self.finalize(r)
        other=pilot_store(remote=self.remote,genesis=self.genesis)
        head,state=other.read()
        self.assertEqual(head,receipt["result_commit"])
        self.assertEqual(state["batches"][-1]["result"]["totals"]["reported_tokens"],30)
        b=other.read_result(receipt["bundle_sha256"])
        self.assertEqual(b["records"],r["records"])
        self.assertEqual(b["canonical_changes"],0)
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            self.finalize(r)
        with self.assertRaisesRegex(ValidationError,"result_already_finalized"):
            other.finalize_mock(r,expected_head=head)

    def test_unknown_usage_is_not_zero_usage(self):
        def fail(p):
            raise TimeoutError()
        r=self.execute(fail)
        totals=self.finalize(r)["totals"]
        self.assertEqual(totals["usage_unknown"],1)
        self.assertEqual(totals["provisional"],0)
        self.assertEqual(totals["reported_tokens"],0)
        self.assertEqual(totals["reserved_tokens"],10000)

    def test_tampered_record_or_ledger_rejected(self):
        r=self.execute()
        head=r["binding"]["claim_commit"]
        for mutate in (lambda b:b["binding"].update(run_id="999"),
                lambda b:b["records"][0]["usage"].update(total_tokens=31),
                lambda b:b["ledger"][0]["receipt"].update(response_sha256="d"*64),
                lambda b:b["records"][0]["identity"].update(model="other"),
                lambda b:b.update(canonical_changes=1),
                lambda b:b.update(records=[]),
                lambda b:b["records"][0].update(raw_response="forbidden")):
            b=copy.deepcopy(r)
            mutate(b)
            with self.assertRaises(ValidationError):
                self.finalize(b)
            self.assertEqual(self.store.read()[0],head)

    def test_missing_bundle_in_history_rejected(self):
        r=self.execute()
        receipt=self.finalize(r)
        head,state=self.store.read()
        tampered=self.commit(state,head)
        self.git("update-ref",REF,tampered,head)
        with self.assertRaisesRegex(ValidationError,"store_result_missing"):
            self.store.read()

    def test_changed_bundle_rejected(self):
        r=self.execute()
        receipt=self.finalize(r)
        head=receipt["result_commit"]
        entries=self.git("ls-tree",head).splitlines()
        blob=self.git("hash-object","-w","--stdin",data=b"{}")
        entries=[line if line.endswith("\treservations.json") else
            "100644 blob "+blob+"\t"+line.split("\t")[1] for line in entries]
        tree=self.git("mktree",data=("\n".join(entries)+"\n").encode())
        bad=self.git("commit-tree",tree,"-p",head,"-m","tampered")
        self.git("update-ref",REF,bad,head)
        with self.assertRaisesRegex(ValidationError,"store_result_digest"):
            self.store.read()

    def test_overrun_kept_in_receipt(self):
        def overrun(p):
            e=envelope(p)
            e["usage"].update(prompt_tokens=10001,completion_tokens=1,total_tokens=10002)
            return encode(e)
        r=self.execute(overrun)
        totals=self.finalize(r)["totals"]
        self.assertEqual(totals["overruns"],1)
        self.assertEqual(totals["reported_tokens"],10002)
        self.assertEqual(totals["reserved_tokens"],10000)

    def test_production_and_probe_writes_disabled(self):
        for store in (pilot_store(),pilot_store(probe=True)):
            with self.assertRaisesRegex(ValidationError,"result_local_only"):
                store.finalize_mock({},expected_head="a"*64)
