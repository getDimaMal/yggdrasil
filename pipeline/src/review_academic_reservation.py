"""Exact frozen academic reservation rehearsal in an isolated local Git store.

No production journal mutation, API transport, live claim or execution grant.
The local rehearsal proves persistence and replay rejection for the real
eight-request identity set without persisting source text or model prompts.
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile

from review_academic_plan import candidate_plan, RESERVED_TOKENS
from review_adapters import ValidationError, digest, encode
from review_git_store import GitReservationStore, REF, FILE
from review_journal import initial
from review_ledger import require

def reserve_frozen_local(store, plan, prepared, *, expected_head):
    """Recompute the exact candidate plan before writing to a fixture only."""
    require(type(store) is GitReservationStore and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir() and not store.read_only,
            "academic_reservation_local_only")
    prepared = tuple(prepared)
    expected = candidate_plan(prepared, activation_id=plan["activation_id"],
        approval_ref=plan["approval_ref"], revision=plan["revision"],
        expires_at=plan["expires_at"], rights_ref=plan["rights_ref"])
    require(encode(expected) == encode(plan), "academic_plan_binding")
    return store.reserve(expected, prepared, expected_head=expected_head,
                         publication_approved=True)

def _fixture_store(root):
    # Git commands use the existing bounded, silent store helper, never a
    # real remote, credentials, checkout, or hooks.
    seed = GitReservationStore(remote=root, genesis="a"*64)
    seed._git(root, "init", "--bare", "--object-format=sha256")
    blob = seed._git(root, "hash-object", "-w", "--stdin",
                     input_bytes=encode(initial())).decode().strip()
    tree = seed._git(root, "mktree",
        input_bytes=("100644 blob "+blob+"\t"+FILE+"\n").encode()).decode().strip()
    genesis = seed._git(root, "commit-tree", tree, "-m", "Local academic rehearsal").decode().strip()
    seed._git(root, "update-ref", REF, genesis)
    return GitReservationStore(remote=root, genesis=genesis)

def verify_local_reservation(prepared, *, revision):
    prepared = tuple(prepared)
    expiry = (datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat()
    def plan(activation):
        return candidate_plan(prepared, activation_id=activation,
            approval_ref="offline-rehearsal-not-authorized", revision=revision,
            expires_at=expiry, rights_ref="offline-rehearsal-not-authorized")
    approved = plan("academic-local-rehearsal")
    with tempfile.TemporaryDirectory(prefix="ygg-academic-journal-") as directory:
        root = Path(directory)/"journal.git"
        root.mkdir()
        store = _fixture_store(root)
        head, before = store.read()
        require(head == store.genesis and before == initial(), "academic_fixture_genesis")
        receipt = reserve_frozen_local(store, approved, prepared, expected_head=head)
        # New controller instance and full Git history validation.
        reopened = GitReservationStore(remote=root, genesis=store.genesis)
        new_head, state = reopened.read()
        require(new_head == receipt["reservation_commit"]
                and digest(encode(state)) == receipt["state_sha256"]
                and len(state["batches"]) == 1, "academic_reservation_readback")
        batch = state["batches"][0]
        require(batch["attempts"] == approved["attempts"]
                and batch["plan_hash"] == digest(encode(approved))
                and "claim" not in batch and "result" not in batch
                and sum(a["reserved_tokens"] for a in batch["attempts"]) == RESERVED_TOKENS,
                "academic_reservation_readback")
        try:
            reserve_frozen_local(reopened, plan("academic-local-replay"), prepared,
                                 expected_head=new_head)
        except ValidationError as exc:
            require(str(exc) == "cross_activation_duplicate", "academic_replay_failure")
        else:
            raise ValidationError("academic_replay_not_rejected")
        require(reopened.read() == (new_head,state), "academic_replay_mutated_state")
        return {"mode":"isolated_local_git_rehearsal", "attempts":8,
                "reserved_tokens":RESERVED_TOKENS, "readback_verified":True,
                "cross_activation_replay_rejected":True, "claim_created":False,
                "provider_calls":0, "production_journal_writes":0,
                "canonical_changes":0, "execution_authorized":False}
