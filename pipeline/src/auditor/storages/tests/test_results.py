import copy
from pathlib import Path
import unittest

from auditor.models.contracts import ValidationError
from auditor.models.integrity import encode
from auditor.tests.fixtures import GitReservationStore, REF
from auditor.tests.fixtures import pilot_store
from auditor.tests.rehearsal import run_local_mock
from auditor.tests.fixtures import envelope

from auditor.tests.fixtures import JournalFixture

class ResultStoreTests(unittest.TestCase):
    def setUp(self):
        self.fixture = JournalFixture(self.addCleanup)

    def execute(self,callback=None):
        a=self.fixture.setup_reservation()
        del a["publication_approved"]
        r=run_local_mock(**a,store=self.fixture.store,
            ledger_path=Path(self.fixture.tmp.name)/"result.sqlite3",
            mock_transport=callback or (lambda p:encode(envelope(p))))
        return r

    def finalize(self,r):
        return self.fixture.store.finalize_mock(r,expected_head=r["binding"]["claim_commit"])

    def test_atomic_bundle_and_receipt_persist(self):
        r=self.execute()
        receipt=self.finalize(r)
        other=pilot_store(remote=self.fixture.remote,genesis=self.fixture.genesis)
        head,state=other.read()
        self.assertEqual(head,receipt["result_commit"])
        self.assertEqual(state["batches"][-1]["result"]["totals"]["reported_tokens"],30)
        b=other.read_result(receipt["bundle_sha256"])
        self.assertEqual(b["records"],r["records"])
        self.assertEqual(b["canonical_changes"],0)
        self.assertEqual((b["schema"],b["version"],b["mode"]),("execution-results",1,"offline_mock"))
        batch=state["batches"][-1]
        self.assertEqual(other._validate_result(b,batch,batch["result"]["claim_commit"]),
                         receipt["totals"])
        unsupported=dict(b,schema="unsupported-results")
        del unsupported["version"]
        with self.assertRaisesRegex(ValidationError,"result_schema"):
            other._validate_result(unsupported,batch,batch["result"]["claim_commit"])
        with self.assertRaises(ValidationError):
            other._validate_result(dict(b,mode="academic_offline_rehearsal"),
                                   batch,batch["result"]["claim_commit"])
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            self.finalize(r)
        with self.assertRaisesRegex(ValidationError,"result_already_finalized"):
            other.finalize_mock(r,expected_head=head)

    def test_invalid_candidate_bundle_is_rejected_before_push(self):
        r = self.execute()
        store = self.fixture.store
        head, previous = store.read()
        batch = previous["batches"][-1]
        bundle = store.checks.build_mock(r, batch, head)
        pointer = store.checks.mock_pointer(bundle, batch, head)
        candidate = copy.deepcopy(previous)
        candidate["batches"][-1]["result"] = pointer
        invalid = dict(bundle, canonical_changes=1)
        pushes = []
        original = store._git

        def watch(directory, *args, **kwargs):
            if args[0] == "push":
                pushes.append(args)
            return original(directory, *args, **kwargs)

        store._git = watch
        with self.assertRaisesRegex(ValidationError, "store_result_missing"):
            store._publish_transition(expected_head=head, publication_approved=True,
                build=lambda *_: (candidate, invalid, None), message="invalid fixture")
        self.assertEqual(pushes, [])
        self.assertEqual(store.read(), (head, previous))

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
            self.assertEqual(self.fixture.store.read()[0],head)

    def test_missing_bundle_in_history_rejected(self):
        r=self.execute()
        receipt=self.finalize(r)
        head,state=self.fixture.store.read()
        tampered=self.fixture.commit(state,head)
        self.fixture.git("update-ref",REF,tampered,head)
        with self.assertRaisesRegex(ValidationError,"store_result_missing"):
            self.fixture.store.read()

    def test_changed_bundle_rejected(self):
        r=self.execute()
        receipt=self.finalize(r)
        head=receipt["result_commit"]
        entries=self.fixture.git("ls-tree",head).splitlines()
        blob=self.fixture.git("hash-object","-w","--stdin",data=b"{}")
        entries=[line if line.endswith("\treservations.json") else
            "100644 blob "+blob+"\t"+line.split("\t")[1] for line in entries]
        tree=self.fixture.git("mktree",data=("\n".join(entries)+"\n").encode())
        bad=self.fixture.git("commit-tree",tree,"-p",head,"-m","tampered")
        self.fixture.git("update-ref",REF,bad,head)
        with self.assertRaisesRegex(ValidationError,"store_result_digest"):
            self.fixture.store.read()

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
