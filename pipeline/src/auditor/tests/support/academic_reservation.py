"""Exact frozen academic reservation rehearsal in an isolated local Git store.

No production journal mutation, API transport, live claim or execution grant.
The local rehearsal proves persistence and replay rejection for the real
eight-request identity set without persisting source text or model prompts.
"""
from datetime import datetime, timedelta, timezone
import secrets
from pathlib import Path
import tempfile

from auditor.tests.support.experiment import candidate_plan
from auditor.tests.support.experiment import RESERVED_TOKENS
from auditor.tests.support.deployment import FILE_ACTIVATION as ACTIVATION_FILE, WORKFLOW, JOB, activation_config, verify_activation, candidate_claim, verify_claim_readback
from auditor.tests.support.deployment import REPOSITORY, BRANCH, ACTOR, activation_message
from auditor.models.contracts import ValidationError
from auditor.models.integrity import digest, encode
from auditor.tests.support.deployment import GitReservationStore, REF, FILE
from auditor.tests.support.deployment import pilot_store
from auditor.models.reservation import initial
from auditor.models.integrity import require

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
    seed = pilot_store(remote=root, genesis="a"*64)
    seed._git(root, "init", "--bare", "--object-format=sha256")
    blob = seed._git(root, "hash-object", "-w", "--stdin",
                     input_bytes=encode(initial())).decode().strip()
    tree = seed._git(root, "mktree",
        input_bytes=("100644 blob "+blob+"\t"+FILE+"\n").encode()).decode().strip()
    genesis = seed._git(root, "commit-tree", tree, "-m", "Local academic rehearsal").decode().strip()
    seed._git(root, "update-ref", REF, genesis)
    return pilot_store(remote=root, genesis=genesis)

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
        reopened = pilot_store(remote=root, genesis=store.genesis)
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

def claim_frozen_local(store, *, plan, prepared, config, env, raw_event,
                       head, parents, message, changes):
    """Exercise the exact claim CAS on a local fixture only."""
    require(type(store) is GitReservationStore and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir() and not store.read_only,
            "academic_claim_local_only")
    with tempfile.TemporaryDirectory() as directory:
        before=store._load(directory)
        binding=verify_activation(plan=plan, prepared=prepared, snapshot=before,
            config=config, env=env, raw_event=raw_event, head=head, parents=parents,
            message=message, changes=changes)
        nonce=secrets.token_hex(32)
        candidate=candidate_claim(before[1],binding=binding,nonce=nonce)
        sha,state_hash=store._publish(directory,before[0],before[1],candidate,
                                     "Consume local academic rehearsal claim")
    result=verify_claim_readback(before=before,after=store.read(),binding=binding,nonce=nonce)
    require(result["claim_commit"]==sha and result["state_sha256"]==state_hash,
            "academic_claim_readback")
    return result

def verify_local_claim(prepared, *, revision, transport=False, publication=False):
    """Use real frozen request identities with explicitly fabricated runner facts."""
    prepared=tuple(prepared)
    plan=candidate_plan(prepared,activation_id="academic-local-claim-rehearsal",
        approval_ref="offline-rehearsal-not-authorized", revision=revision,
        expires_at=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat(),
        rights_ref="offline-rehearsal-not-authorized")
    with tempfile.TemporaryDirectory(prefix="ygg-academic-claim-") as directory:
        root=Path(directory)/"journal.git"
        root.mkdir()
        store=_fixture_store(root)
        reservation=reserve_frozen_local(store,plan,prepared,expected_head=store.genesis)["reservation_commit"]
        activation="b"*64
        message=activation_message(plan,reservation)
        env=dict(GITHUB_ACTIONS="true",RUNNER_ENVIRONMENT="github-hosted",
            GITHUB_REPOSITORY=REPOSITORY,GITHUB_REF=BRANCH,GITHUB_EVENT_NAME="push",
            GITHUB_ACTOR=ACTOR,GITHUB_TRIGGERING_ACTOR=ACTOR,GITHUB_RUN_ATTEMPT="1",
            GITHUB_WORKFLOW_REF=WORKFLOW,GITHUB_WORKFLOW_SHA=activation,
            GITHUB_SHA=activation,GITHUB_RUN_ID="123",GITHUB_JOB=JOB)
        event=dict(ref=BRANCH,repository={"full_name":REPOSITORY},sender={"login":ACTOR},
            created=False,deleted=False,forced=False,before=revision,after=activation,
            head_commit={"id":activation,"message":message})
        args=dict(plan=plan,prepared=prepared,config=activation_config(plan,reservation),
            env=env,raw_event=event,head=activation,parents=[revision],message=message,
            changes=["A\t"+ACTIVATION_FILE])
        before=store.read()
        rejected=0
        for mutation in (
            dict(env=dict(env,GITHUB_RUN_ATTEMPT="2")),
            dict(env=dict(env,GITHUB_JOB="verify")),
            dict(env=dict(env,GITHUB_WORKFLOW_REF="other")),
            dict(changes=["A\t"+ACTIVATION_FILE,"M\tpipeline/src/auditor/transport.py"]),
            dict(config=args["config"]+b" ")):
            try:
                claim_frozen_local(store,**{**args,**mutation})
            except ValidationError:
                rejected+=1
            else:
                raise ValidationError("academic_invalid_activation_accepted")
            require(store.read()==before,"academic_rejection_mutated_state")
        receipt=claim_frozen_local(store,**args)
        reopened=pilot_store(remote=root,genesis=store.genesis)
        after=reopened.read()
        require(receipt["claim_commit"]==after[0]
                and receipt["execution_authorized"] is False,"academic_claim_readback")
        try:
            claim_frozen_local(reopened,**args)
        except ValidationError:
            require(reopened.read()==after,"academic_replay_mutated_state")
        else:
            raise ValidationError("academic_claim_replay")
        if publication:
            from auditor.tests.support.academic_publication import verify_atomic_publication
            return verify_atomic_publication(store,plan,prepared,receipt,directory)
        if transport:
            from auditor.tests.support.academic_results import verify_transport_rehearsal
            result=verify_transport_rehearsal(plan,prepared,after,receipt,directory)
            require(reopened.read()==after,"academic_fixture_journal_mutation")
            return result
        return {"mode":"isolated_local_claim_rehearsal","attempts":8,
            "claim_readback_verified":True,"invalid_activations_rejected":rejected,
            "claim_replay_rejected":True,"runner_metadata":"fabricated_fixture",
            "provider_calls":0,"production_journal_writes":0,
            "canonical_changes":0,"execution_authorized":False}
