"""Shared current-format synthetic experiment and isolated external dependencies."""
from auditor.adapters import github
from auditor.adapters.transport import _bounded_post
from auditor.manifests import load_infrastructure
from auditor.tests.profile_fixture import ProfileFixture, digest as fixture_digest, encode as fixture_encode
from auditor.models.infrastructure import JournalConfiguration, WorkflowIdentity
from auditor.models.context import ExecutionTrust, ExecutionContext
from auditor.models.integrity import digest, encode, require, HEX
from auditor.models.journal import initial_state, is_terminal
from auditor.services import planning, publication, authorization
from auditor.services.experiment import Experiment
from auditor.services.owner import compose_journal
from auditor.services.owner import journal_checks
from auditor.storage.journal import GitJournal, JournalChecks, FILE
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from shutil import copyfile
from types import SimpleNamespace
import json
import secrets
import subprocess
import tempfile

# All shared execution tests use fabricated data, never a repository experiment.
_PROFILE_DIRECTORY = tempfile.TemporaryDirectory()
PROFILE_ROOT = Path(_PROFILE_DIRECTORY.name)
_PROFILE_FIXTURE = ProfileFixture(PROFILE_ROOT, task_count=4)
EXPERIMENT = _PROFILE_FIXTURE.experiment
PROFILE_PATH = _PROFILE_FIXTURE.entry["profile"]
PROFILE_BLOB = _PROFILE_FIXTURE.entry["git_blob_sha256"]
PROTOCOL = EXPERIMENT.profile.protocol_id

IDENTITY = WorkflowIdentity(repository="fixture/auditor", ref="refs/heads/experiment/test-only",
    actor="fixture-owner", workflow_path=".github/workflows/test-fixture.yml",
    workflow_id=1, workflow_name="Fixture workflow", job_key="fixture-job",
    job_name="Fixture job", activation_path="pipeline/.auditor-activation.json")


def profile_document():
    """Return a fresh mutable copy; the shared pinned inputs stay unchanged."""
    return json.loads((PROFILE_ROOT / PROFILE_PATH).read_bytes())


def profile_checkout(directory):
    root = Path(directory)
    paths = [PROFILE_PATH] + [ref["path"] for ref in profile_document()["inputs"].values()]
    for path in paths:
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(PROFILE_ROOT / path, target)
    return root


@dataclass(frozen=True)
class SyntheticIdentityFixture:
    """Only local unit tests allow synthetic requests or altered request bytes.

    Production Experiment.validate_identity remains exact and profile-bound.
    """
    experiment: Experiment

    @property
    def profile(self):
        return self.experiment.profile

    def validators(self):
        return self.experiment.validators()

    def prepare_synthetic(self, validator_id):
        return self.experiment.prepare_synthetic(validator_id)

    def validate_identity(self, identity):
        if identity["scope"] != "synthetic":
            return self.experiment.validate_identity(identity)
        validator = self.experiment.validators().get(identity["validator_id"])
        require(validator is not None
                and (identity["provider"], identity["model"]) == (validator.provider.id, validator.model.name),
                "journal_model")
        expected = self.experiment.prepare_synthetic(validator.id).identity
        require(all(identity[k] == v for k, v in expected.items() if k != "request_sha256"),
                "journal_identity")


MOCK_EXPERIMENT = SyntheticIdentityFixture(EXPERIMENT)


RESERVED_TOKENS = EXPERIMENT.profile.policy.reserved_tokens
SPACING_SECONDS = EXPERIMENT.profile.policy.spacing_seconds

REVIEWED_JOURNAL_CHECKS = journal_checks(EXPERIMENT, IDENTITY)
REPOSITORY, BRANCH, ACTOR = IDENTITY.repository, IDENTITY.ref, IDENTITY.actor
WORKFLOW, JOB, FILE_ACTIVATION = IDENTITY.workflow, IDENTITY.job_key, IDENTITY.activation_path
WORKFLOW_ID, WORKFLOW_NAME, JOB_NAME = IDENTITY.workflow_id, IDENTITY.workflow_name, IDENTITY.job_name
# Test-only, non-existent remote; no test may fetch or write this journal.
INFRASTRUCTURE_FIXTURE = PROFILE_ROOT / "infrastructure.json"
INFRASTRUCTURE_FIXTURE.write_bytes(encode({"schema": "experiment-infrastructure", "version": 3,
    "profile_blob": PROFILE_BLOB, "workflow": asdict(IDENTITY),
    "runtime": {"claim_wait_seconds": 150, "claim_poll_seconds": 3,
        "checkout_git_timeout_seconds": 30,
        "transport": {"connect_timeout_seconds": 10, "request_timeout_seconds": 60}},
    "journal": {"experiment_directory": "data/studies/example/experiments/" + EXPERIMENT.profile.experiment_id,
        "git_timeout_seconds": 45}}))
DEPLOYMENT = ExecutionTrust(INFRASTRUCTURE_FIXTURE, digest(INFRASTRUCTURE_FIXTURE.read_bytes()),
    PROFILE_BLOB, EXPERIMENT.profile.validators[0].provider.credential_ref)
_, STORAGE, RUNTIME = load_infrastructure(DEPLOYMENT, reviewed_revision="a"*64)
REMOTE, REF, GENESIS = STORAGE.remote, STORAGE.ref, STORAGE.genesis
PROBE_REF = "refs/heads/experiment/test-only-auditor-probe"

def reviewed_journal():
    """Fabricated remote configuration for rejection/metadata checks only."""
    return compose_journal(configuration=STORAGE, experiment=EXPERIMENT,
        context=ExecutionContext(IDENTITY, STORAGE, "a"*64, DEPLOYMENT, RUNTIME))


def probe_journal():
    return GitJournal(checks=REVIEWED_JOURNAL_CHECKS,
        configuration=replace(STORAGE, ref=PROBE_REF, read_only=True))


def local_journal(*, remote, genesis):
    """Only an absolute local path; synthetic identity exceptions never escape."""
    require(isinstance(remote, Path) and remote.is_absolute(), "local_mock_only")
    checks = JournalChecks(
        partial(planning.validate_identity, experiment=MOCK_EXPERIMENT),
        partial(publication.validate_mock_bundle, experiment=EXPERIMENT))
    return GitJournal(checks=checks,
        configuration=JournalConfiguration(remote, REF, genesis, STORAGE.git_timeout_seconds))


def validate_mock_gate(plan, prepared, journal_snapshot, reservation_commit,
                  activation_sha, event, *, identity=None, experiment, now=None):
    """Synthetic-only execution boundary; not an academic authorization."""
    binding = authorization.validate_reservation_binding(plan, journal_snapshot, reservation_commit,
                                           activation_sha, event, now=now, identity=identity,experiment=experiment)
    # Regenerate the exact synthetic requests for this isolated fixture.
    require(plan["scope"] == "synthetic", "live_execution_disabled")
    require(0 < len(prepared) <= len(experiment.validators()), "gate_batch_size")
    for p in prepared:
        require(p == experiment.prepare_synthetic(p.validator.id), "gate_prepared")
    expected = sorted((p.identity for p in prepared), key=lambda i:i["request_sha256"])
    require(encode(expected) == encode([a["identity"] for a in plan["attempts"]]),
            "gate_request_set")
    return binding


def _require_local(store, code):
    require(not store.read_only, "store_probe_read_only")
    require(isinstance(store.configuration.remote, Path) and store.configuration.remote.is_dir(), code)


def reserve_local(store, plan, prepared, *, expected_head, publication_approved=False,
                  experiment=MOCK_EXPERIMENT):
    """Fixture-only reservation; use the same persistence transaction as the owner."""
    _require_local(store, "store_reservation_local_only")
    require(isinstance(expected_head, str) and HEX.fullmatch(expected_head), "store_expected_head")
    def build(head, previous):
        candidate = planning.reserve_batch(previous, plan, prepared, experiment=experiment)
        return candidate, None, candidate["batches"][-1]["plan_sha256"]
    plan_hash, sha, state_hash = store._publish_transition(
        expected_head=expected_head, publication_approved=publication_approved,
        build=build, message="Reserve synthetic fixture")
    return {"reservation_commit": sha, "previous_commit": expected_head,
            "state_sha256": state_hash, "plan_sha256": plan_hash}


def claim_local(store, *, plan, prepared, reservation_commit, activation_sha, event,
                publication_approved=False):
    """Consume a local synthetic claim via the shared CAS, never a remote run."""
    _require_local(store, "store_claim_local_only")
    require(isinstance(reservation_commit, str) and HEX.fullmatch(reservation_commit), "store_expected_head")
    nonce = secrets.token_hex(32)
    def build(head, previous):
        binding = validate_mock_gate(plan, prepared, (head, previous),
            reservation_commit, activation_sha, event, identity=IDENTITY, experiment=MOCK_EXPERIMENT)
        candidate = planning.claim_batch(previous, binding=binding, nonce=nonce,
                                         experiment=MOCK_EXPERIMENT)
        return candidate, None, binding
    binding, sha, state_hash = store._publish_transition(expected_head=reservation_commit,
        publication_approved=publication_approved, build=build, message="Claim synthetic fixture")
    return {**binding, "claim_commit": sha, "claim_nonce": nonce, "state_sha256": state_hash}


def finalize_local_mock(store, result, *, expected_head):
    """Keep fabricated receipts separate from the live publication service."""
    require(not store.read_only and isinstance(store.configuration.remote, Path)
            and store.configuration.remote.is_dir(), "result_local_only")
    require(isinstance(expected_head, str) and HEX.fullmatch(expected_head), "store_expected_head")
    def build(head, previous):
        require(bool(previous["batches"]), "result_claim")
        batch = previous["batches"][-1]
        require("claim" in batch and not is_terminal(batch), "result_already_finalized")
        bundle = publication.build_bundle(result, batch, head, experiment=EXPERIMENT)
        pointer = publication.result_pointer(bundle, batch, head, experiment=EXPERIMENT)
        candidate = json.loads(encode(previous))
        candidate["batches"][-1]["result"] = pointer
        return candidate, bundle, pointer
    pointer, sha, state_hash = store._publish_transition(expected_head=expected_head,
        publication_approved=True, build=build, message="Finalize synthetic fixture")
    return {"result_commit": sha, "state_sha256": state_hash, **pointer}


PROVIDERS = {
    "provider-a": {"endpoint": "https://provider-a.example/v1/chat",
                   "credential_ref": "PROVIDER_A_API_KEY", "wire_protocol": "chat-completions-reasoning-v1"},
    "provider-b": {"endpoint": "https://provider-b.example/v2/chat",
                   "credential_ref": "PROVIDER_B_SECRET", "wire_protocol": "chat-completions-zero-cost-v1"},
}
MODELS = {
    "model-a": {"provider_id": "provider-a", "model_name": "fixture/model-a"},
    "model-b": {"provider_id": "provider-b", "model_name": "fixture/model-b"},
}


DECISION = {"relation": "equivalent", "grade_comparison": "same_or_overlapping",
            "rationale": "Both require integer addition.", "left_components": ["addition"],
            "right_components": ["addition"], "evidence_ids": ["A", "B"]}

def envelope(p, decision=None):
    return {"model": p.validator.model.name, "choices": [{"finish_reason": "stop",
            "message": {"content": json.dumps(DECISION if decision is None else decision)}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30,
                      **({"cost": 0} if p.validator.provider.wire_protocol == "chat-completions-zero-cost-v1" else {})}}


def provider_wire_fixture(prepared):
    """Fabricate an offline alternate-provider wire contract, never a pilot model."""
    from dataclasses import replace
    import json
    from auditor.models.catalog import Provider, Model
    from auditor.models.wire import build_request

    provider = Provider("wire-fixture-provider", "https://example.invalid/chat", "FIXTURE_API_KEY", "chat-completions-zero-cost-v1")
    model = Model("wire-fixture", provider.id, "fixture/not-a-real-model")
    validator = replace(prepared.validator, id="wire-fixture", model=model, provider=provider,
                        reasoning_effort=None)
    original = json.loads(prepared.body)
    raw = build_request(validator, original["messages"][0]["content"],
        original["response_format"], json.loads(original["messages"][1]["content"]),
        strict_privacy=True)
    return replace(prepared, validator=validator, body=raw)


def init_local_journal(root, *, factory=local_journal):
    # Git commands use the existing bounded, silent store helper, never a
    # real remote, credentials, checkout, or hooks.
    require(isinstance(root, Path) and root.is_absolute() and root.is_dir(), "local_mock_only")
    seed = factory(remote=root, genesis="a"*64)
    require(seed.configuration.remote == root, "local_mock_only")
    seed._run_git(root, "init", "--bare", "--object-format=sha256")
    blob = seed._run_git(root, "hash-object", "-w", "--stdin",
                     input_bytes=encode(initial_state())).decode().strip()
    entries = ["100644 blob "+blob+"\t"+FILE]
    if seed.configuration.profile_blob is not None:
        from auditor.storage.journal import PROFILE_FILE
        pin = seed._run_git(root, "hash-object", "-w", "--stdin",
            input_bytes=encode({"profile_blob": seed.configuration.profile_blob})).decode().strip()
        entries.append("100644 blob "+pin+"\t"+PROFILE_FILE)
    tree = seed._run_git(root, "mktree",
        input_bytes=("\n".join(entries)+"\n").encode()).decode().strip()
    genesis = seed._run_git(root, "commit-tree", tree, "-m", "Local academic rehearsal").decode().strip()
    seed._run_git(root, "update-ref", seed.ref, genesis)
    return factory(remote=root, genesis=genesis)


class JournalFixture:
    def __init__(self, add_cleanup):
        self.tmp = tempfile.TemporaryDirectory()
        add_cleanup(self.tmp.cleanup)
        self.remote = Path(self.tmp.name)/"journal.git"
        self.remote.mkdir()
        self.store = init_local_journal(self.remote)
        self.genesis = self.store.genesis
        self.p = EXPERIMENT.prepare_synthetic("validator-a")
    def git(self,*args,data=None):
        return subprocess.run(["git","-C",str(self.remote),"-c","user.name=fixture",
            "-c","user.email=fixture@example.invalid",*args],input=data,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True).stdout.decode().strip()
    def commit(self,state,parent=None):
        blob=self.git("hash-object","-w","--stdin",data=encode(state))
        tree=self.git("mktree",data=("100644 blob "+blob+"\treservations.json\n").encode())
        return self.git("commit-tree",tree,* (["-p",parent] if parent else []),"-m","fixture")
    def plan(self,activation="a"):
        return planning.build_plan(activation_id=activation,approval_ref="fixture",revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=[self.p],reservations={self.p.identity["request_sha256"]:10000},
            provider_budgets={"fixture-provider":{"requests":1,"tokens":10000}},rights_ref="fixture", experiment=EXPERIMENT)
    def reserve(self,head,activation="a",approved=True):
        return reserve_local(self.store, self.plan(activation),[self.p],
                                  expected_head=head,publication_approved=approved)

    def setup_reservation(self):
        plan = self.plan()
        r = reserve_local(self.store, plan,[self.p],expected_head=self.genesis,
                               publication_approved=True)
        head = r["reservation_commit"]
        event = dict(repository=REPOSITORY,ref=BRANCH,actor=ACTOR,event_name="push",
                     run_attempt=1,before=head,after="b"*64,run_id="123",
                     message=authorization.activation_message(plan,head))
        return dict(plan=plan,prepared=[self.p],reservation_commit=head,
                    activation_sha="b"*64,event=event,publication_approved=True)


def approval_record(profile, *, owner=ACTOR):
    """Plain approval input. Creating it does not invoke authorization."""
    policy = profile.policy
    return {
        "schema": "owner-approval", "version": 2, "profile_blob": profile.profile_blob,
        "activation_id": "unit-test-only", "revision": "a" * 64,
        "approved_at": "2026-01-01T00:00:00+00:00",
        "expires_at": "2026-01-01T01:00:00+00:00", "owner": owner,
        "rights_ref": "test-rights", "account_ref": "test-account",
        "environment_ref": "test-env", "paid_budget": 0,
        "requests": policy.max_requests, "reserved_tokens": policy.reserved_tokens,
        "minute_tokens": policy.minute_tokens, "daily_tokens_available": policy.reserved_tokens,
        "daily_requests_available": policy.max_requests,
        "exclusive_account_window": True, "public_subset_only": True,
        "publish_normalized_results": True,
    }


class ExecutionFixture:
    """Known input snapshots for authorization and publication unit tests.

    Do not execute planning, claim, observation or publication validators to
    construct their own inputs. Live-shaped integration tests separately
    exercise the real transitions against disposable local infrastructure.
    """

    def __init__(self):
        self.approval = approval_record(EXPERIMENT.profile)
        self.now = "2026-01-01T00:01:00+00:00"
        self.plan = {
            "schema": "batch-plan", "version": 1,
            "activation_id": "unit-test-only",
            "approval_ref": "owner-approval-" + fixture_digest(fixture_encode(self.approval)),
            "rights_ref": "test-rights", "revision": "a" * 64,
            "expires_at": "2026-01-01T01:00:00+00:00", "paid_budget": 0,
            "scope": "fixture_alignment",
            "provider_budgets": {"fixture-provider": {"requests": 12, "tokens": 37848}},
            "attempts": _PROFILE_FIXTURE.expected_attempts(),
        }
        self.binding = {
            "run_id": "123", "activation_sha": "b" * 64,
            "reservation_commit": "c" * 64,
            "plan_sha256": fixture_digest(fixture_encode(self.plan)),
        }
        self.reserved = {
            "schema": "reservation-journal", "version": 2,
            "batches": [{
                "plan_sha256": self.binding["plan_sha256"],
                "activation_id": self.plan["activation_id"],
                "revision": self.plan["revision"],
                "reserved_at": self.now, "expires_at": self.plan["expires_at"],
                "attempts": deepcopy(self.plan["attempts"]),
            }],
        }
        self.run, self.job = workflow_records(IDENTITY, self.binding["activation_sha"])
        self.final_run, self.final_job = workflow_records(
            IDENTITY, self.binding["activation_sha"], completed=True
        )
        observation = {
            "repository": IDENTITY.repository, "workflow": IDENTITY.workflow,
            "workflow_id": 1, "workflow_name": IDENTITY.workflow_name,
            "run_id": "123", "job_id": "456", "job": IDENTITY.job_name,
            "run_attempt": 1, "event": "push", "branch": IDENTITY.ref,
            "head_sha": "b" * 64, "activation_sha": "b" * 64,
            "workflow_status": "in_progress", "job_status": "in_progress",
            "workflow_conclusion": None, "job_conclusion": None,
        }
        self.claimed = deepcopy(self.reserved)
        self.batch = self.claimed["batches"][0]
        self.batch["claim"] = {
            "run_id": "123", "activation_sha": "b" * 64,
            "reservation_commit": "c" * 64, "nonce": "d" * 64,
            "claimed_at": "2026-01-01T00:02:00+00:00", "observation": observation,
        }
        self.final_observation = dict(
            observation, workflow_status="completed", job_status="completed",
            workflow_conclusion="success", job_conclusion="success",
        )
        self.head = "e" * 64
        self.runner = self._runner_receipt()

    def _runner_receipt(self):
        # A known receipt: two successful attempts, then ten unattempted.
        evidence = {
            task["task_id"]: [task["left"]["node"]["id"], task["right"]["node"]["id"]]
            for task in _PROFILE_FIXTURE.tasks
        }
        records, ledger = [], []
        for attempt in self.plan["attempts"]:
            identity = deepcopy(attempt["identity"])
            records.append({"identity": identity, "status": "not_run"})
            ledger.append({
                "request_sha256": identity["request_sha256"],
                "provider": identity["provider"], "reserved_tokens": attempt["reserved_tokens"],
                "status": "pending", "reserved_at": None, "finished_at": None, "receipt": None,
            })
        for index, (reserved_at, finished_at) in enumerate((
            ("2026-01-01T00:03:00+00:00", "2026-01-01T00:03:02+00:00"),
            ("2026-01-01T00:04:03+00:00", "2026-01-01T00:04:05+00:00"),
        )):
            record = records[index]
            usage = {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}
            record.update(
                status="provisional",
                decision={
                    "relation": "equivalent", "grade_comparison": "same_or_overlapping",
                    "rationale": "Unit test data only.",
                    "left_components": ["test"], "right_components": ["test"],
                    "evidence_ids": evidence[record["identity"]["task_id"]],
                },
                usage=usage, response_sha256="f" * 64,
            )
            ledger[index].update(
                status="finished", reserved_at=reserved_at, finished_at=finished_at,
                receipt={
                    "status": "provisional", "usage": dict(usage),
                    "response_sha256": "f" * 64, "reservation_exceeded": False,
                },
            )
        return {
            "schema": "execution-results", "version": 2, "mode": "live",
            "binding": {**self.binding, "claim_commit": self.head},
            "records": records, "ledger": ledger, "canonical_changes": 0,
        }

    def observed(self):
        """Known input bundle, assembled without publication code."""
        return {
            **deepcopy(self.runner),
            "origin": {
                **self.final_observation,
                "receipt_sha256": fixture_digest(fixture_encode(self.runner)),
            },
        }

    def observe_runner(self, runner):
        """Explicitly exercise receipt framing and observed publication."""
        lines = publication.receipt_lines(
            runner, self.batch, self.head, experiment=EXPERIMENT
        )
        logs = "\n".join("2026-01-01T00:10:00.000Z " + line for line in lines)
        return publication.attach_observed_receipt(
            logs, batch=self.batch, claim_commit=self.head,
            observation=self.final_observation, experiment=EXPERIMENT, identity=IDENTITY,
        )

    def check_claim_readback(self, **changes):
        args = dict(
            before=(self.binding["reservation_commit"], self.reserved),
            after=(self.head, self.claimed), binding=self.binding,
            nonce="d" * 64, now="2026-01-01T00:02:01+00:00", observed_required=True,
        )
        return authorization.verify_claim_readback(
            **{**args, **changes}, experiment=EXPERIMENT, identity=IDENTITY
        )


def post_synthetic(prepared, key, *, run):
    """One bounded POST; never returns raw error text or logs the key.

    No environment lookup or default runner. The trusted caller must
    independently authorize the actual execution context; a test fixture
    callback is not that authority.
    """
    require(prepared.validator == EXPERIMENT.validators().get(prepared.validator.id)
            and prepared == EXPERIMENT.prepare_synthetic(prepared.validator.id),
            "transport_synthetic_only")
    return _bounded_post(prepared,key,run=run,approved_validator=EXPERIMENT.validators()[prepared.validator.id], transport=RUNTIME.transport, policy=EXPERIMENT.profile.policy)

class CurlFixture:
    def __init__(self,p,*,status=b"200",returncode=0,body=None,version=b"curl 8.4.0",timeout=False):
        self.p=p
        self.status=status
        self.returncode=returncode
        self.body=encode(envelope(p)) if body is None else body
        self.version=version
        self.timeout=timeout
        self.calls=[]
    def __call__(self,args,**kw):
        if "--version" in args:
            return SimpleNamespace(returncode=0,stdout=self.version)
        self.calls.append((args,kw))
        if self.timeout:
            raise subprocess.TimeoutExpired(args,1)
        request=Path(args[args.index("--data-binary")+1][1:])
        self.request=request.read_bytes()
        self.request_mode=request.stat().st_mode & 0o777
        self.response=Path(args[args.index("--output")+1])
        self.response.write_bytes(self.body)
        return SimpleNamespace(returncode=self.returncode,stdout=self.status)


def workflow_records(identity, activation_sha, *, completed=False):
    """Fabricated GitHub records; no API call or authority."""
    status, conclusion = ("completed", "success") if completed else ("in_progress", None)
    api = "https://api.github.com/repos/" + identity.repository + "/actions/"
    common = {"head_branch": identity.ref.removeprefix("refs/heads/"),
        "head_sha": activation_sha, "run_attempt": 1,
        "status": status, "conclusion": conclusion}
    run = {**common, "id": 123, "repository": {"full_name": identity.repository},
        "head_repository": {"full_name": identity.repository}, "event": "push",
        "path": identity.workflow_path, "workflow_id": identity.workflow_id,
        "name": identity.workflow_name}
    job = {**common, "id": 456, "run_id": 123, "run_url": api + "runs/123",
        "url": api + "jobs/456", "name": identity.job_name, "workflow_name": identity.workflow_name}
    return run, job


class BatchCurlFixture:
    """One deterministic fake subprocess for synthetic and offline rehearsal batches.

    Matches the exact wire body and endpoint and delegates file handling to
    CurlFixture. It has no real subprocess callback or credential reader.
    """
    def __init__(self, prepared, *, fault=None, rehearsal=False):
        require(fault in (None, "unavailable", "unknown", "invalid_response", "overrun", "short_wait"),
                "academic_fixture_fault")
        self.prepared = tuple(prepared)
        self.fault = fault
        self.rehearsal = rehearsal
        self.requests = []
        self.waits = []
        self.elapsed = 0.0

    def clock(self):
        return self.elapsed

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.elapsed += seconds - 1 if self.fault == "short_wait" else seconds

    def __call__(self, args, **kwargs):
        if "--version" in args:
            return SimpleNamespace(returncode=0, stdout=b"curl 8.4.0")
        raw = Path(args[args.index("--data-binary")+1][1:]).read_bytes()
        matches = [p for p in self.prepared if p.body == raw
                   and p.validator.provider.endpoint == args[-1]]
        require(len(matches) == 1, "academic_fixture_endpoint")
        p = matches[0]
        self.requests.append(p)
        self.elapsed += 2
        if self.fault == "unavailable":
            return CurlFixture(p, status=b"429", body=b"")(args, **kwargs)
        if self.fault == "unknown":
            return CurlFixture(p, returncode=28, status=b"", body=b"")(args, **kwargs)
        if self.fault == "invalid_response":
            return CurlFixture(p, body=b"invalid")(args, **kwargs)
        decision = None
        if self.rehearsal:
            decision = {"relation": "equivalent", "grade_comparison": "same_or_overlapping",
                "rationale": "OFFLINE FIXTURE ONLY; not a scientific conclusion.",
                "left_components": ["fixture"], "right_components": ["fixture"],
                "evidence_ids": list(p.primary_ids)}
        response = envelope(p, decision)
        if self.fault == "overrun":
            response["usage"].update(prompt_tokens=100000, total_tokens=100020)
        return CurlFixture(p, body=encode(response))(args, **kwargs)
