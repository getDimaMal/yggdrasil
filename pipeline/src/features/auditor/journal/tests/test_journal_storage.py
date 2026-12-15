import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import pytest
from features.auditor.auditor_service import (
    build_observed_claim_candidate,
    build_reservation_candidate,
)
from features.auditor.auditor_utils import ValidationError, digest, encode
from features.auditor.experiment import build_activation_message
from features.auditor.journal import JournalStorage, create_initial_state
from features.auditor.models.infrastructure_model import JournalConfiguration
from features.auditor.tests.fixtures import (
    EXPERIMENT,
    IDENTITY,
    RUNTIME,
    approval_record,
    init_experiment_journal,
    workflow_records,
)
from pipeline_composition import compose_authorization, compose_github, compose_planning


class TestJournalStorage:
    """All persistent lifecycle checks use a parented single-branch repository."""

    @pytest.fixture(autouse=True)
    def _context(self, request):
        tmp = tempfile.TemporaryDirectory()
        request.addfinalizer(tmp.cleanup)
        self.root = Path(tmp.name)
        self.experiment = EXPERIMENT
        self.identity = IDENTITY
        self.owner = "data/studies/example/experiments/" + EXPERIMENT.profile.experiment_id
        self.journal_path = self.owner + "/reservations.json"
        self.infrastructure = encode(
            {
                "schema": "experiment-infrastructure",
                "version": 3,
                "profile_blob": self.experiment.profile.profile_blob,
                "workflow": asdict(self.identity),
                "journal": {"experiment_directory": self.owner, "git_timeout_seconds": 45},
                "runtime": asdict(RUNTIME),
            }
        )
        self.store = init_experiment_journal(
            self.root,
            experiment=self.experiment,
            identity=self.identity,
            infrastructure=self.infrastructure,
            experiment_directory=self.owner,
            files={
                "pipeline/src/runner.py": b"reviewed code",
                ".github/workflows/review.yml": b"reviewed workflow",
                self.owner + "/tasks.json": self.experiment.profile.tasks_bytes,
                "README.md": b"project readme",
            },
        )
        self.genesis = self.store.genesis
        self.ref = self.store.ref
        now = datetime.now(timezone.utc)
        self.approval = dict(
            approval_record(self.experiment.profile, owner=self.identity.actor),
            revision=self.genesis,
            approved_at=(now - timedelta(seconds=5)).isoformat(),
            expires_at=(now + timedelta(minutes=30)).isoformat(),
        )

    def git(self, *args, **kwargs):
        return self.store._run_git(self.root, *args, **kwargs).decode().strip()

    def reopen(self, **changes):
        return JournalStorage(
            checks=self.store.checks, configuration=replace(self.store.configuration, **changes)
        )

    def reserve(self, store=None, *, expected_head=None, approval=None, publication_approved=True):
        store = store or self.store
        approval = approval or self.approval

        def build(_, previous):
            plan, state = build_reservation_candidate(
                previous,
                approval,
                identity=self.identity,
                planning=compose_planning(self.experiment),
                authorization=compose_authorization(self.experiment),
            )
            return state, None, plan

        plan, sha, _ = store.publish_transition(
            expected_head=expected_head or self.genesis,
            publication_approved=publication_approved,
            build=build,
            message="Reserve fixture",
        )
        return plan, sha

    def prepare(self):
        self.plan, self.reservation = self.reserve()
        self.config = compose_authorization(self.experiment).build_activation(
            self.approval, self.reservation, identity=self.identity
        )
        self.activation = self.store.activate(
            self.config, expected_head=self.reservation, publication_approved=True
        )["activation_sha"]

    def claim(self, store=None, *, publication_approved=True, event_changes=None, job_changes=None):
        store = store or self.store
        run, job = workflow_records(self.identity, self.activation)
        event = dict(
            repository=self.identity.repository,
            ref=self.identity.ref,
            actor=self.identity.actor,
            event_name="push",
            run_attempt=1,
            before=self.reservation,
            after=self.activation,
            run_id="123",
            message=build_activation_message(self.plan, self.reservation),
        )
        event.update(event_changes or {})
        job.update(job_changes or {})
        snapshot = store.read_reservation(self.reservation, activation_sha=self.activation)

        def build(head, previous):
            assert (head, previous) == (self.activation, snapshot[1])
            binding, state = build_observed_claim_candidate(
                snapshot,
                self.plan,
                event=event,
                activation_sha=self.activation,
                run=run,
                job=job,
                nonce="d" * 64,
                identity=self.identity,
                planning=compose_planning(self.experiment),
                authorization=compose_authorization(self.experiment),
                github=compose_github(),
            )
            return state, None, binding

        binding, head, _ = store.publish_transition(
            expected_head=self.activation,
            publication_approved=publication_approved,
            build=build,
            message="Claim fixture",
        )
        return head, binding

    def tamper(self, head, replacements, error):
        tree = self.store._replace_tree_files(self.root, head, replacements)
        bad = self.git("commit-tree", tree, "-p", head, "-m", "Tampered fixture")
        self.git("update-ref", self.ref, bad, head)
        try:
            with pytest.raises(ValidationError, match=error):
                self.store.read()
        finally:
            self.git("update-ref", self.ref, head, bad)

    def test_reservation_preserves_complete_reviewed_tree(self):
        assert self.store.read() == (self.genesis, create_initial_state())
        assert len(self.git("rev-list", "--parents", "-n", "1", self.genesis).split()) == 2
        _, head = self.reserve()
        assert self.reopen().read()[0] == head
        changed = self.git("diff-tree", "--no-commit-id", "--name-only", "-r", self.genesis, head)
        assert changed == self.journal_path
        assert self.git("show", head + ":pipeline/src/runner.py") == "reviewed code"

    def test_rejects_mutated_frozen_files_and_independent_pins(self, subtests):
        _, head = self.reserve()
        for path in (
            "pipeline/src/runner.py",
            ".github/workflows/review.yml",
            self.owner + "/profile.json",
            self.owner + "/infrastructure.json",
            self.owner + "/tasks.json",
            "README.md",
        ):
            with subtests.test(path=path):
                self.tamper(head, {path: b"tampered"}, "store_frozen_tree")
        for field, error in (
            ("profile_blob", "store_profile_binding"),
            ("infrastructure_sha256", "store_infrastructure_binding"),
        ):
            with subtests.test(field=field), pytest.raises(ValidationError, match=error):
                self.reopen(**{field: "0" * 64}).read()

    def test_rejects_unregistered_paths_and_empty_subtrees(self):
        _, head = self.reserve()
        self.tamper(head, {self.owner + "/unexpected.json": b"{}"}, "store_tree")
        empty = self.git("mktree", input_bytes=b"")
        entries = self.git("ls-tree", head) + "\n040000 tree " + empty + "\tunexpected\n"
        tree = self.git("mktree", input_bytes=entries.encode())
        bad = self.git("commit-tree", tree, "-p", self.genesis, "-m", "Unexpected subtree")
        self.git("update-ref", self.ref, bad, head)
        with pytest.raises(ValidationError, match="store_tree_changes"):
            self.store.read()

    def test_rejects_rollback_sibling_and_merge_of_reviewed_genesis(self, subtests):
        parent = self.git("rev-parse", self.genesis + "^")
        tree = self.git("rev-parse", self.genesis + "^{tree}")
        sibling = self.git("commit-tree", tree, "-p", parent, "-m", "Unreviewed start")
        merge = self.git(
            "commit-tree", tree, "-p", self.genesis, "-p", sibling, "-m", "Invalid merge"
        )
        for head in (parent, sibling, merge):
            with subtests.test(head=head):
                self.git("update-ref", self.ref, head, self.genesis)
                try:
                    with pytest.raises(ValidationError):
                        self.store.read()
                finally:
                    self.git("update-ref", self.ref, self.genesis, head)

    def test_rejects_deleted_ref_and_never_reinitializes(self):
        self.git("update-ref", "-d", self.ref)
        with pytest.raises(ValidationError):
            self.store.read()
        with pytest.raises(ValidationError):
            self.reserve()

    def test_rejects_reset_and_unsupported_journal_schema(self):
        _, head = self.reserve()
        self.tamper(
            head, {self.journal_path: encode(create_initial_state())}, "journal_not_append_only"
        )
        self.tamper(
            head,
            {self.journal_path: encode({"schema": "unknown", "batches": []})},
            "journal_schema",
        )

    def test_requires_flat_ref_complete_configuration_and_current_contract(self, subtests):
        for changes in (
            {"ref": "refs/heads/experiment/nested/name"},
            {"ref": "refs/heads/dev"},
            {"experiment_directory": "data/../elsewhere"},
            {"profile_blob": None},
            {"activation_path": None},
            {"infrastructure_sha256": None},
        ):
            with subtests.test(changes=changes), pytest.raises(ValidationError):
                self.reopen(**changes)
        with pytest.raises(ValidationError, match="store_experiment_directory"):
            JournalConfiguration(
                self.root,
                "refs/heads/historical",
                self.genesis,
                45,
                read_only=True,
                profile_blob=self.experiment.profile.profile_blob,
            )

    def test_run_git_uses_reviewed_timeout_and_hides_diagnostics(self):
        store = self.reopen(git_timeout_seconds=17)
        with patch(
            "features.auditor.journal.journal_storage.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, stdout=b"ok", stderr=b""),
        ) as run:
            assert store._run_git(self.root, "status") == b"ok"
            assert run.call_args.kwargs["timeout"] == 17
        with patch(
            "features.auditor.journal.journal_storage.subprocess.run",
            side_effect=subprocess.TimeoutExpired("git", 17),
        ):
            with pytest.raises(ValidationError, match="git_operation_unknown"):
                store._run_git(self.root, "status")

    def test_reservation_requires_approval_revision_and_fresh_head(self):
        with pytest.raises(ValidationError, match="publication_approval"):
            self.reserve(publication_approved=False)
        with pytest.raises(ValidationError, match="store_reservation_revision"):
            self.reserve(approval=dict(self.approval, revision="f" * 64))
        _, head = self.reserve()
        with pytest.raises(ValidationError, match="store_stale_head"):
            self.reserve()
        with pytest.raises(ValidationError, match="cross_activation_duplicate"):
            self.reserve(expected_head=head, approval=dict(self.approval, activation_id="replay"))
        assert self.store.read()[0] == head

    def test_read_only_store_rejects_publication(self):
        readonly = self.reopen(read_only=True)
        assert readonly.read() == self.store.read()
        with pytest.raises(ValidationError, match="store_probe_read_only"):
            self.reserve(readonly)
        with pytest.raises(ValidationError, match="store_probe_read_only"):
            readonly.close(
                expected_head=self.genesis, reason="interrupted", publication_approved=True
            )
        self.prepare()
        with pytest.raises(ValidationError, match="store_probe_read_only"):
            readonly.activate(
                self.config, expected_head=self.reservation, publication_approved=True
            )
        with pytest.raises(ValidationError, match="store_probe_read_only"):
            self.claim(readonly)
        assert self.store.read()[0] == self.activation

    def test_exact_reserve_activate_claim_history_and_no_replay(self):
        self.prepare()
        parents = self.git("rev-list", "--parents", "-n", "1", self.activation)
        assert parents == self.activation + " " + self.reservation
        claim, binding = self.claim()
        assert self.git("rev-list", "--parents", "-n", "1", claim) == claim + " " + self.activation
        assert binding["reservation_commit"] == self.reservation
        assert self.reopen().read()[1]["batches"][-1]["claim"]["activation_sha"] == self.activation
        reservation = self.store.read_reservation(self.reservation, activation_sha=self.activation)
        assert reservation[0] == self.reservation
        with pytest.raises(ValidationError):
            self.claim(self.reopen())
        self.tamper(
            claim, {self.journal_path: encode(create_initial_state())}, "journal_not_append_only"
        )

    def test_rejects_wrong_activation_and_unauthorized_claim(self, subtests):
        self.plan, self.reservation = self.reserve()
        raw = compose_authorization(self.experiment).build_activation(
            self.approval, "b" * 64, identity=self.identity
        )
        with pytest.raises(ValidationError):
            self.store.activate(raw, expected_head=self.reservation, publication_approved=True)
        self.config = compose_authorization(self.experiment).build_activation(
            self.approval, self.reservation, identity=self.identity
        )
        self.activation = self.store.activate(
            self.config, expected_head=self.reservation, publication_approved=True
        )["activation_sha"]
        with pytest.raises(ValidationError):
            self.store.activate(
                self.config, expected_head=self.activation, publication_approved=True
            )
        self.tamper(
            self.activation,
            {self.identity.activation_path: self.config + b" "},
            "store_activation_transition",
        )
        for changes in (
            {"publication_approved": False},
            {"event_changes": {"run_attempt": 2}},
            {"event_changes": {"before": self.genesis}},
            {"job_changes": {"name": "other"}},
        ):
            with subtests.test(changes=changes), pytest.raises(ValidationError):
                self.claim(**changes)
        assert self.store.read()[0] == self.activation

    def test_rejects_claim_without_activation(self):
        self.plan, self.reservation = self.reserve()

        def build(_, previous):
            binding = {
                "run_id": "123",
                "activation_sha": "b" * 64,
                "reservation_commit": self.reservation,
                "plan_sha256": digest(encode(self.plan)),
            }
            state = compose_planning(self.experiment).claim_batch(
                previous, binding=binding, nonce="d" * 64
            )
            return state, None, binding

        with pytest.raises(ValidationError, match="store_claim_activation"):
            self.store.publish_transition(
                expected_head=self.reservation,
                publication_approved=True,
                build=build,
                message="Invalid claim",
            )
        assert self.store.read()[0] == self.reservation

    def race(self, operation):
        barrier = Barrier(2, timeout=10)

        def worker(_):
            store = self.reopen()
            original = store._run_git

            def sync(directory, *args, **kwargs):
                if args[0] == "push":
                    barrier.wait()
                return original(directory, *args, **kwargs)

            store._run_git = sync
            try:
                return operation(store)
            except ValidationError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(worker, range(2)))
        winners = [result for result in outcomes if result is not None]
        assert len(winners) == 1
        return winners[0]

    def test_reservation_allows_only_one_cas_winner(self):
        _, head = self.race(self.reserve)
        assert self.store.read()[0] == head

    def test_claim_allows_only_one_cas_winner(self):
        self.prepare()
        head, _ = self.race(self.claim)
        assert self.store.read()[0] == head
