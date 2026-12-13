from auditor.storage.journal import GitJournal
import copy
import json
import tempfile
import unittest
from unittest.mock import patch
from auditor.models.integrity import ValidationError
from dataclasses import replace
from pathlib import Path
import subprocess
from auditor.models.integrity import encode
from auditor.models.journal import initial_state

from auditor.tests.fixtures import REF
from auditor.tests.fixtures import local_journal
from auditor.tests.fixtures import reviewed_journal
from auditor.tests.fixtures import probe_journal
from auditor.tests.fixtures import JournalFixture
from auditor.tests.fixtures import init_local_journal
from auditor.tests.fixtures import GENESIS
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier


from auditor.tests.rehearsal import run_local_mock
from auditor.tests.fixtures import envelope


from auditor.services import planning
from auditor.tests.fixtures import MOCK_EXPERIMENT, EXPERIMENT, reserve_local, claim_local, finalize_local_mock
from auditor.services import publication

class TestGitJournal(unittest.TestCase):
    def _setup_current_profile(self):
        from pathlib import Path
        from auditor.tests.profile_fixture import ProfileFixture

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = ProfileFixture(self.root)
        self.entry = self.fixture.entry
        self.experiment = self.fixture.experiment
        self.profile = self.experiment.profile

    def _setup_git_store(self):
        self.fixture = JournalFixture(self.addCleanup)

    def execute(self,callback=None):
        a=self.fixture.setup_reservation()
        del a["publication_approved"]
        r=run_local_mock(**a,store=self.fixture.store,
            ledger_path=Path(self.fixture.tmp.name)/"result.sqlite3",
            mock_transport=callback or (lambda p:encode(envelope(p))))
        return r

    def finalize(self,r):
        return finalize_local_mock(self.fixture.store, r,expected_head=r["binding"]["claim_commit"])

    def test_read_checks_profile_binding_in_every_snapshot(self):
        self._setup_current_profile()
        from dataclasses import replace
        from auditor.models.infrastructure import JournalConfiguration
        from auditor.models.integrity import encode
        from auditor.models.journal import initial_state
        from auditor.services.owner import journal_checks
        from auditor.storage.journal import GitJournal, PROFILE_FILE
        from auditor.tests.fixtures import IDENTITY, init_local_journal
        checks = journal_checks(self.experiment, IDENTITY)
        pin = self.profile.profile_blob
        def factory(*, remote, genesis):
            return GitJournal(checks=checks, configuration=JournalConfiguration(
                remote, "refs/heads/local-profile", genesis, 45, profile_blob=pin))
        root = self.root / "local-journal.git"
        root.mkdir()
        store = init_local_journal(root, factory=factory)
        self.assertEqual(store.read(), (store.genesis, initial_state()))
        for wrong in ("0"*64, None):
            with self.subTest(pin=wrong), self.assertRaises(ValidationError):
                GitJournal(checks=checks, configuration=replace(
                    store.configuration, profile_blob=wrong)).read()
        # A descendant cannot silently replace the immutable profile marker.
        blob = store._run_git(root, "hash-object", "-w", "--stdin",
            input_bytes=encode({"profile_blob": "0"*64})).decode().strip()
        entries = [line for line in store._run_git(root, "ls-tree", store.genesis).decode().splitlines()
                   if not line.endswith("\t"+PROFILE_FILE)]
        entries.append("100644 blob "+blob+"\t"+PROFILE_FILE)
        tree = store._run_git(root, "mktree", input_bytes=("\n".join(entries)+"\n").encode()).decode().strip()
        changed = store._run_git(root, "commit-tree", tree, "-p", store.genesis,
            "-m", "Tampered fixture").decode().strip()
        store._run_git(root, "update-ref", store.ref, changed)
        with self.assertRaisesRegex(ValidationError, "store_profile_binding"):
            store.read()

    def _profile_journal_with_parent(self):
        self._setup_current_profile()
        from auditor.models.infrastructure import JournalConfiguration
        from auditor.services.owner import journal_checks
        from auditor.tests.fixtures import IDENTITY

        def factory(*, remote, genesis):
            return GitJournal(checks=journal_checks(self.experiment, IDENTITY),
                configuration=JournalConfiguration(
                    remote, "refs/heads/local-profile", genesis, 45,
                    profile_blob=self.profile.profile_blob))

        root = self.root / "local-journal.git"
        root.mkdir()
        store = init_local_journal(root, factory=factory)

        def git(*args, **kwargs):
            return store._run_git(root, *args, **kwargs).decode().strip()

        # The pre-genesis tree intentionally contains no journal at all.
        parent_tree = git("mktree", input_bytes=b"")
        parent = git("commit-tree", parent_tree, "-m", "Unrelated project history")
        tree = git("rev-parse", store.genesis + "^{tree}")
        genesis = git("commit-tree", tree, "-p", parent, "-m", "Pinned journal start")
        git("update-ref", store.ref, genesis, store.genesis)
        return factory(remote=root, genesis=genesis), git, parent, tree

    def test_read_accepts_parented_profile_genesis(self):
        store, git, parent, _ = self._profile_journal_with_parent()
        self.assertEqual(git("rev-list", "--parents", "-n", "1", store.genesis),
                         f"{store.genesis} {parent}")
        self.assertEqual(store.read(), (store.genesis, initial_state()))

    def test_read_validates_transitions_after_parented_genesis(self):
        store, git, _, _ = self._profile_journal_with_parent()
        from auditor.services.authorization import plan_from_approval
        from auditor.tests.fixtures import IDENTITY, approval_record

        now = "2026-01-01T00:01:00+00:00"
        plan = plan_from_approval(approval_record(self.profile),
            identity=IDENTITY, experiment=self.experiment, now=now)

        def reserve(_, previous):
            state = planning.append_validated_plan(
                previous, plan, experiment=self.experiment, now=now)
            return state, None, state

        state, head, _ = store._publish_transition(
            expected_head=store.genesis, publication_approved=True,
            build=reserve, message="Reserve fixture batch")
        self.assertEqual(len(state["batches"]), 1)
        self.assertEqual(store.read(), (head, state))

        tree = git("rev-parse", store.genesis + "^{tree}")
        reset = git("commit-tree", tree, "-p", head, "-m", "Invalid reset")
        git("update-ref", store.ref, reset, head)
        with self.assertRaisesRegex(ValidationError, "journal_not_append_only"):
            store.read()

    def test_read_rejects_rollback_before_pinned_genesis(self):
        store, git, parent, _ = self._profile_journal_with_parent()
        git("update-ref", store.ref, parent, store.genesis)
        with self.assertRaises(ValidationError):
            store.read()

    def test_read_rejects_sibling_of_pinned_genesis(self):
        store, git, parent, tree = self._profile_journal_with_parent()
        sibling = git("commit-tree", tree, "-p", parent, "-m", "Unreviewed journal start")
        git("update-ref", store.ref, sibling, store.genesis)
        # The pinned genesis is not reachable from this fetched ref at all.
        with self.assertRaises(ValidationError):
            store.read()

    def test_read_rejects_merge_after_pinned_genesis(self):
        store, git, parent, tree = self._profile_journal_with_parent()
        sibling = git("commit-tree", tree, "-p", parent, "-m", "Unreviewed journal start")
        merge = git("commit-tree", tree, "-p", store.genesis, "-p", sibling,
                    "-m", "Invalid merge")
        git("update-ref", store.ref, merge, store.genesis)
        with self.assertRaisesRegex(ValidationError, "store_history"):
            store.read()

    def test_run_git_uses_reviewed_timeout(self):
        self._setup_git_store()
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

    def test_reserve_persists_and_rejects_replay(self):
        self._setup_git_store()
        h,s=self.fixture.store.read()
        self.assertEqual((h,s),(self.fixture.genesis,initial_state()))
        receipt=self.fixture.reserve(h)
        other=local_journal(remote=self.fixture.remote,genesis=self.fixture.genesis)
        new,state=other.read()
        self.assertEqual(new,receipt["reservation_commit"])
        self.assertEqual(len(state["batches"]),1)
        with self.assertRaisesRegex(ValidationError,"cross_activation_duplicate"):
            reserve_local(other, self.fixture.plan("b"),[self.fixture.p],expected_head=new,publication_approved=True)

    def test_reserve_rejects_stale_head_and_missing_approval(self):
        self._setup_git_store()
        with self.assertRaisesRegex(ValidationError,"publication_approval"):
            self.fixture.reserve(self.fixture.genesis,approved=False)
        self.fixture.reserve(self.fixture.genesis)
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            self.fixture.reserve(self.fixture.genesis,"b")

    def test_read_never_reinitializes_deleted_ref(self):
        self._setup_git_store()
        self.fixture.git("update-ref","-d",REF)
        with self.assertRaises(ValidationError):
            self.fixture.store.read()
        with self.assertRaises(ValidationError):
            self.fixture.reserve(self.fixture.genesis)

    def test_read_rejects_nonappend_history(self):
        self._setup_git_store()
        first=self.fixture.reserve(self.fixture.genesis)["reservation_commit"]
        reset=self.fixture.commit(initial_state(),first)
        self.fixture.git("update-ref",REF,reset,first)
        with self.assertRaisesRegex(ValidationError,"journal_not_append_only"):
            self.fixture.store.read()

    def test_reserve_rejects_racing_write(self):
        self._setup_git_store()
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

    def test_read_rejects_unsupported_schema_even_read_only(self):
        self._setup_git_store()
        unsupported = {"schema": "unsupported-reservation-journal", "batches": []}
        old_genesis = self.fixture.commit(unsupported)
        self.fixture.git("update-ref", REF, old_genesis, self.fixture.genesis)
        ordinary = local_journal(remote=self.fixture.remote, genesis=old_genesis)
        readonly = GitJournal(checks=ordinary.checks,
            configuration=replace(ordinary.configuration, read_only=True))
        for store in (ordinary, readonly):
            with self.assertRaisesRegex(ValidationError, "journal_schema"):
                store.read()
        with self.assertRaisesRegex(ValidationError, "store_probe_read_only"):
            readonly.close(expected_head=old_genesis, reason="interrupted", publication_approved=True)
        self.assertEqual(self.fixture.git("rev-parse", REF), old_genesis)

    def test_reserve_and_claim_reject_remote_writes(self):
        store = reviewed_journal()
        with patch.object(store, "_load", side_effect=AssertionError("remote read")):
            with self.assertRaisesRegex(ValidationError, "store_reservation_local_only"):
                reserve_local(store, {}, [], expected_head=GENESIS, publication_approved=True)
            with self.assertRaisesRegex(ValidationError, "store_claim_local_only"):
                claim_local(store, plan={}, prepared=[], reservation_commit=GENESIS,
                    activation_sha="b"*64, event={}, publication_approved=True)

    def test_claim_is_permanent_across_controllers(self):
        self._setup_git_store()
        a = self.fixture.setup_reservation()
        r = claim_local(self.fixture.store, **a)
        other = local_journal(remote=self.fixture.remote,genesis=self.fixture.genesis)
        head,state = other.read()
        self.assertEqual(head,r["claim_commit"])
        self.assertEqual(state["batches"][-1]["claim"]["nonce"],r["claim_nonce"])
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            claim_local(other, **a)
        # A new run ID cannot consume the same reservation.
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            claim_local(other, **dict(a,event=dict(a["event"],run_id="124")))

    def test_claim_allows_only_one_git_lease_winner(self):
        self._setup_git_store()
        a = self.fixture.setup_reservation()
        barrier = Barrier(2, timeout=10)
        def worker():
            store = local_journal(remote=self.fixture.remote,genesis=self.fixture.genesis)
            original = store._run_git
            def sync(directory,*args,**kwargs):
                if args[0] == "push":
                    barrier.wait()
                return original(directory,*args,**kwargs)
            store._run_git = sync
            try:
                return claim_local(store, **a)
            except ValidationError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _:worker(),range(2)))
        winners = [x for x in outcomes if x is not None]
        self.assertEqual(len(winners),1)
        self.assertEqual(self.fixture.store.read()[0],winners[0]["claim_commit"])

    def test_claim_rejects_invalid_event_without_consuming(self):
        self._setup_git_store()
        a = self.fixture.setup_reservation()
        with self.assertRaisesRegex(ValidationError,"gate_event"):
            claim_local(self.fixture.store, **dict(a,event=dict(a["event"],run_attempt=2)))
        self.assertEqual(self.fixture.store.read()[0],a["reservation_commit"])

    def test_claim_never_recovers_lost_acknowledgment(self):
        self._setup_git_store()
        a = self.fixture.setup_reservation()
        original = self.fixture.store._run_git
        def lost(directory,*args,**kwargs):
            value = original(directory,*args,**kwargs)
            if args[0] == "push":
                raise ValidationError("git_operation_unknown")
            return value
        self.fixture.store._run_git = lost
        with self.assertRaisesRegex(ValidationError,"git_operation_unknown"):
            claim_local(self.fixture.store, **a)
        other = local_journal(remote=self.fixture.remote,genesis=self.fixture.genesis)
        self.assertIn("claim",other.read()[1]["batches"][-1])
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            claim_local(other, **a)

    def test_read_rejects_rewritten_claim_history(self):
        self._setup_git_store()
        a = self.fixture.setup_reservation()
        before = self.fixture.store.read()[1]
        r = claim_local(self.fixture.store, **a)
        claimed = self.fixture.store.read()[1]
        with self.assertRaisesRegex(ValidationError,"claim_already_consumed"):
            planning.claim_batch(claimed,binding={k:r[k] for k in ("run_id","activation_sha",
                        "reservation_commit","plan_sha256")},nonce="f"*64, experiment=MOCK_EXPERIMENT)
        with self.assertRaisesRegex(ValidationError,"claim_parent_binding"):
            planning.verify_transition(before,claimed,previous_commit="f"*64, experiment=MOCK_EXPERIMENT)
        reset = self.fixture.commit(before,r["claim_commit"])
        self.fixture.git("update-ref",REF,reset,r["claim_commit"])
        with self.assertRaisesRegex(ValidationError,"journal_not_append_only"):
            self.fixture.store.read()

    def test_claim_requires_publication_approval(self):
        self._setup_git_store()
        a = self.fixture.setup_reservation()
        with self.assertRaisesRegex(ValidationError,"publication_approval"):
            claim_local(self.fixture.store, **dict(a,publication_approved=False))
        self.assertEqual(self.fixture.store.read()[0],a["reservation_commit"])

    def test_reserve_and_claim_reject_probe_writes(self):
        self._setup_git_store()
        p=probe_journal()
        with self.assertRaisesRegex(ValidationError,"store_probe_read_only"):
            reserve_local(p, {},[],expected_head="a"*64,publication_approved=True)
        with self.assertRaisesRegex(ValidationError,"store_probe_read_only"):
            claim_local(p, plan={},prepared=[],reservation_commit="a"*64,
                    activation_sha="b"*64,event={},publication_approved=True)

    def test_finalize_mock_persists_bundle_and_receipt_atomically(self):
        self._setup_git_store()
        r=self.execute()
        receipt=self.finalize(r)
        other=local_journal(remote=self.fixture.remote,genesis=self.fixture.genesis)
        head,state=other.read()
        self.assertEqual(head,receipt["result_commit"])
        self.assertEqual(state["batches"][-1]["result"]["totals"]["reported_tokens"],30)
        b=other.read_result(receipt["bundle_sha256"])
        self.assertEqual(b["records"],r["records"])
        self.assertEqual(b["canonical_changes"],0)
        self.assertEqual((b["schema"],b["version"],b["mode"]),("execution-results",2,"mock"))
        batch=state["batches"][-1]
        self.assertEqual(other._validate_result(b,batch,batch["result"]["claim_commit"]),
                         receipt["totals"])
        unsupported=dict(b,schema="unsupported-results")
        del unsupported["version"]
        with self.assertRaisesRegex(ValidationError,"result_schema"):
            other._validate_result(unsupported,batch,batch["result"]["claim_commit"])
        with self.assertRaises(ValidationError):
            other._validate_result(dict(b,mode="rehearsal"),
                                   batch,batch["result"]["claim_commit"])
        with self.assertRaisesRegex(ValidationError,"store_stale_head"):
            self.finalize(r)
        with self.assertRaisesRegex(ValidationError,"result_already_finalized"):
            finalize_local_mock(other, r,expected_head=head)

    def test_publish_transition_rejects_invalid_bundle_before_push(self):
        self._setup_git_store()
        r = self.execute()
        store = self.fixture.store
        head, previous = store.read()
        batch = previous["batches"][-1]
        bundle = publication.build_bundle(r, batch, head, experiment=EXPERIMENT)
        pointer = publication.result_pointer(bundle, batch, head, experiment=EXPERIMENT)
        candidate = copy.deepcopy(previous)
        candidate["batches"][-1]["result"] = pointer
        invalid = dict(bundle, canonical_changes=1)
        pushes = []
        original = store._run_git

        def watch(directory, *args, **kwargs):
            if args[0] == "push":
                pushes.append(args)
            return original(directory, *args, **kwargs)

        store._run_git = watch
        with self.assertRaisesRegex(ValidationError, "store_result_missing"):
            store._publish_transition(expected_head=head, publication_approved=True,
                build=lambda *_: (candidate, invalid, None), message="invalid fixture")
        self.assertEqual(pushes, [])
        self.assertEqual(store.read(), (head, previous))

    def test_finalize_mock_distinguishes_unknown_usage(self):
        self._setup_git_store()
        def fail(p):
            raise TimeoutError()
        r=self.execute(fail)
        totals=self.finalize(r)["totals"]
        self.assertEqual(totals["usage_unknown"],1)
        self.assertEqual(totals["provisional"],0)
        self.assertEqual(totals["reported_tokens"],0)
        self.assertEqual(totals["reserved_tokens"],10000)

    def test_finalize_mock_rejects_tampered_record_or_ledger(self):
        self._setup_git_store()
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

    def test_read_rejects_missing_bundle(self):
        self._setup_git_store()
        r=self.execute()
        receipt=self.finalize(r)
        head,state=self.fixture.store.read()
        tampered=self.fixture.commit(state,head)
        self.fixture.git("update-ref",REF,tampered,head)
        with self.assertRaisesRegex(ValidationError,"store_result_missing"):
            self.fixture.store.read()

    def test_read_rejects_changed_bundle(self):
        self._setup_git_store()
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

    def test_finalize_mock_preserves_overrun_receipt(self):
        self._setup_git_store()
        def overrun(p):
            e=envelope(p)
            e["usage"].update(prompt_tokens=10001,completion_tokens=1,total_tokens=10002)
            return encode(e)
        r=self.execute(overrun)
        totals=self.finalize(r)["totals"]
        self.assertEqual(totals["overruns"],1)
        self.assertEqual(totals["reported_tokens"],10002)
        self.assertEqual(totals["reserved_tokens"],10000)

    def test_finalize_mock_rejects_remote_and_probe_writes(self):
        self._setup_git_store()
        for store in (reviewed_journal(),probe_journal()):
            with self.assertRaisesRegex(ValidationError,"result_local_only"):
                finalize_local_mock(store, {},expected_head="a"*64)


class TestExperimentTree(unittest.TestCase):
    """Real disposable SHA-256 Git repository with an owning data directory."""

    def setUp(self):
        from auditor.models.infrastructure import JournalConfiguration
        from auditor.storage.journal import FILE, PROFILE_FILE

        self.fixture = JournalFixture(self.addCleanup)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.owner = "data/studies/test-study/experiments/test-experiment"
        self.ref = "refs/heads/experiment/test-experiment"
        self.profile_path = self.owner + "/" + PROFILE_FILE
        self.journal_path = self.owner + "/" + FILE
        profile = b'{"fixture":true}'
        seed = self.fixture.store
        seed._run_git(self.root, "init", "--bare", "--object-format=sha256")
        pin = seed._run_git(self.root, "hash-object", "-w", "--stdin",
                            input_bytes=profile).decode().strip()
        self.store = GitJournal(checks=seed.checks, configuration=JournalConfiguration(
            self.root, self.ref, "a"*64, 45, profile_blob=pin,
            experiment_directory=self.owner))
        empty = self.git("mktree", input_bytes=b"")
        tree = self.store._replace_tree_files(self.root, empty, {
            self.profile_path: profile,
            self.journal_path: encode(initial_state()),
            "pipeline/src/runner.py": b"reviewed code",
            ".github/workflows/review.yml": b"reviewed workflow",
            self.owner + "/tasks.json": b"reviewed tasks",
            "README.md": b"project readme",
        })
        genesis = self.git("commit-tree", tree, "-m", "Freeze fixture")
        self.git("update-ref", self.ref, genesis)
        self.store = GitJournal(checks=seed.checks, configuration=replace(
            self.store.configuration, genesis=genesis))
        self.genesis = genesis

    def git(self, *args, **kwargs):
        return self.store._run_git(self.root, *args, **kwargs).decode().strip()

    def reserve(self):
        return reserve_local(self.store, self.fixture.plan(), [self.fixture.p],
            expected_head=self.genesis, publication_approved=True)["reservation_commit"]

    def test_reservation_preserves_complete_reviewed_tree(self):
        self.assertEqual(self.store.read(), (self.genesis, initial_state()))
        head = self.reserve()
        self.assertEqual(self.store.read()[0], head)
        self.assertEqual(self.git("diff-tree", "--no-commit-id", "--name-only",
                                  "-r", self.genesis, head), self.journal_path)
        self.assertEqual(self.git("show", head + ":pipeline/src/runner.py"), "reviewed code")

    def test_rejects_changes_outside_journal_even_with_valid_reservation(self):
        head = self.reserve()
        for path in ("pipeline/src/runner.py", ".github/workflows/review.yml",
                     self.profile_path, self.owner + "/tasks.json", "README.md"):
            with self.subTest(path=path):
                tree = self.store._replace_tree_files(self.root, head, {path: b"tampered"})
                bad = self.git("commit-tree", tree, "-p", head, "-m", "Tamper fixture")
                self.git("update-ref", self.ref, bad, head)
                try:
                    with self.assertRaisesRegex(ValidationError, "store_frozen_tree"):
                        self.store.read()
                finally:
                    self.git("update-ref", self.ref, head, bad)

    def test_rejects_unregistered_new_path(self):
        head = self.reserve()
        tree = self.store._replace_tree_files(self.root, head, {
            self.owner + "/unexpected.json": b"{}"})
        bad = self.git("commit-tree", tree, "-p", head, "-m", "Unexpected fixture")
        self.git("update-ref", self.ref, bad, head)
        with self.assertRaisesRegex(ValidationError, "store_tree"):
            self.store.read()

    def test_requires_flat_experiment_ref_and_domain_directory(self):
        for changes in ({"ref": "refs/heads/experiment/nested/name"},
                        {"ref": "refs/heads/dev"},
                        {"experiment_directory": "data/../elsewhere"},
                        {"profile_blob": None}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                replace(self.store.configuration, **changes)

    def test_rejects_empty_subtree_added_with_reservation(self):
        head = self.reserve()
        empty = self.git("mktree", input_bytes=b"")
        entries = self.git("ls-tree", head) + "\n040000 tree " + empty + "\tunexpected\n"
        tree = self.git("mktree", input_bytes=entries.encode())
        bad = self.git("commit-tree", tree, "-p", self.genesis, "-m", "Unexpected subtree")
        self.git("update-ref", self.ref, bad, head)
        with self.assertRaisesRegex(ValidationError, "store_tree_changes"):
            self.store.read()


class TestSingleBranchLifecycle(unittest.TestCase):
    def setUp(self):
        from datetime import datetime, timezone, timedelta
        from auditor.models.infrastructure import JournalConfiguration
        from auditor.models.integrity import digest
        from auditor.services.owner import journal_checks
        from auditor.tests.fixtures import EXPERIMENT, IDENTITY, PROFILE_ROOT, PROFILE_PATH, approval_record

        self.experiment = EXPERIMENT
        self.identity = replace(IDENTITY, ref="refs/heads/experiment/lifecycle-fixture",
                                activation_path="pipeline/.auditor-activation.json")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.owner = "data/studies/example/experiments/" + EXPERIMENT.profile.experiment_id
        profile = (PROFILE_ROOT / PROFILE_PATH).read_bytes()
        infrastructure = b'{"fixture":true}'
        checks = journal_checks(EXPERIMENT, self.identity)
        self.store = GitJournal(checks=checks, configuration=JournalConfiguration(
            self.root, self.identity.ref, "a"*64, 45, profile_blob=EXPERIMENT.profile.profile_blob,
            experiment_directory=self.owner, activation_path=self.identity.activation_path,
            infrastructure_sha256=digest(infrastructure)))
        self.git("init", "--bare", "--object-format=sha256")
        empty = self.git("mktree", input_bytes=b"")
        tree = self.store._replace_tree_files(self.root, empty, {
            self.owner + "/profile.json": profile,
            self.owner + "/infrastructure.json": infrastructure,
            self.owner + "/reservations.json": encode(initial_state()),
            "pipeline/src/runner.py": b"reviewed code",
        })
        self.genesis = self.git("commit-tree", tree, "-m", "Freeze fixture")
        self.git("update-ref", self.identity.ref, self.genesis)
        self.store = GitJournal(checks=checks, configuration=replace(
            self.store.configuration, genesis=self.genesis))
        now = datetime.now(timezone.utc)
        self.approval = dict(approval_record(EXPERIMENT.profile, owner=self.identity.actor),
            revision=self.genesis, approved_at=(now-timedelta(seconds=5)).isoformat(),
            expires_at=(now+timedelta(minutes=30)).isoformat())

    def git(self, *args, **kwargs):
        return self.store._run_git(self.root, *args, **kwargs).decode().strip()

    def reserve(self):
        from auditor.services.owner import reservation_candidate
        def build(_, previous):
            plan, state = reservation_candidate(previous, self.approval,
                identity=self.identity, experiment=self.experiment)
            return state, None, plan
        self.plan, self.reservation, _ = self.store._publish_transition(
            expected_head=self.genesis, publication_approved=True,
            build=build, message="Reserve fixture")
        return self.reservation

    def activate(self):
        from auditor.services.authorization import live_activation
        self.config = live_activation(self.approval, self.reservation,
            identity=self.identity, experiment=self.experiment)
        receipt = self.store.activate(self.config, expected_head=self.reservation,
                                      publication_approved=True)
        self.activation = receipt["activation_sha"]
        return self.activation

    def claim(self):
        from auditor.services.authorization import activation_message
        from auditor.services.owner import observed_claim_candidate
        from auditor.tests.fixtures import workflow_records
        run, job = workflow_records(self.identity, self.activation)
        event = dict(repository=self.identity.repository, ref=self.identity.ref,
            actor=self.identity.actor, event_name="push", run_attempt=1,
            before=self.reservation, after=self.activation, run_id="123",
            message=activation_message(self.plan, self.reservation))
        snapshot = self.store.read_reservation(self.reservation, activation_sha=self.activation)
        def build(head, previous):
            self.assertEqual((head, previous), (self.activation, snapshot[1]))
            binding, state = observed_claim_candidate(snapshot, self.plan, event=event,
                activation_sha=self.activation, run=run, job=job, nonce="d"*64,
                identity=self.identity, experiment=self.experiment)
            return state, None, binding
        binding, head, _ = self.store._publish_transition(expected_head=self.activation,
            publication_approved=True, build=build, message="Claim fixture")
        return head, binding

    def test_exact_reserve_activate_claim_history(self):
        self.reserve()
        self.activate()
        self.assertEqual(self.git("rev-list", "--parents", "-n", "1", self.activation),
                         self.activation + " " + self.reservation)
        claim, binding = self.claim()
        self.assertEqual(self.git("rev-list", "--parents", "-n", "1", claim),
                         claim + " " + self.activation)
        self.assertEqual(binding["reservation_commit"], self.reservation)
        self.assertEqual(self.store.read()[1]["batches"][-1]["claim"]["activation_sha"], self.activation)
        self.assertEqual(self.store.read_reservation(self.reservation,
                         activation_sha=self.activation)[0], self.reservation)
        with self.assertRaises(ValidationError):
            self.claim()

    def test_rejects_activation_without_matching_reservation(self):
        self.reserve()
        from auditor.services.authorization import live_activation
        raw = live_activation(self.approval, "b"*64, identity=self.identity,
                              experiment=self.experiment)
        with self.assertRaises(ValidationError):
            self.store.activate(raw, expected_head=self.reservation, publication_approved=True)
        self.assertEqual(self.store.read()[0], self.reservation)
        self.activate()
        with self.assertRaises(ValidationError):
            self.store.activate(self.config, expected_head=self.activation,
                                publication_approved=True)

    def test_rejects_claim_without_activation(self):
        self.reserve()
        from auditor.services.planning import claim_batch
        from auditor.models.integrity import digest
        def build(_, previous):
            binding = {"run_id": "123", "activation_sha": "b"*64,
                       "reservation_commit": self.reservation, "plan_sha256": digest(encode(self.plan))}
            state = claim_batch(previous, binding=binding, nonce="d"*64,
                                experiment=self.experiment)
            return state, None, binding
        with self.assertRaisesRegex(ValidationError, "store_claim_activation"):
            self.store._publish_transition(expected_head=self.reservation,
                publication_approved=True, build=build, message="Invalid claim")
        self.assertEqual(self.store.read()[0], self.reservation)
