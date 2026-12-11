"""Shared current-format synthetic experiment and isolated external dependencies."""
from auditor.adapters import github
from auditor.adapters.learning_commons import stream_frozen_source, verify_node
from auditor.adapters.transport import _bounded_post
from auditor.manifests import load_reviewed_infrastructure
from auditor.tests.profile_fixture import ProfileFixture
from auditor.models.infrastructure import StoreConfiguration, WorkflowIdentity
from auditor.models.context import DeploymentTrust, ExecutionContext
from auditor.models.integrity import digest, encode, require
from auditor.models.receipts import result_envelope
from auditor.models.journal import initial
from auditor.protocols.academic_alignment import render_payload
from auditor.services import planning, execution, publication, authorization
from auditor.services.authorization import SCHEMA, activation_config, activation_message
from auditor.services.owner import compose_reservation_store as configured_store
from auditor.services.owner import store_checks
from auditor.storage.journal import GitReservationStore, StoreChecks, FILE
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from shutil import copyfile
from types import SimpleNamespace
from unittest.mock import patch
import json
import subprocess
import tempfile

# All shared execution tests use fabricated data, never a repository experiment.
_PROFILE_DIRECTORY = tempfile.TemporaryDirectory()
PROFILE_ROOT = Path(_PROFILE_DIRECTORY.name)
FIXTURE = ProfileFixture(PROFILE_ROOT, task_count=4)
EXPERIMENT = FIXTURE.experiment
PROFILE = FIXTURE.document
PROFILE_PATH = FIXTURE.entry["profile"]
PROFILE_BLOB = FIXTURE.entry["git_blob_sha256"]
PROTOCOL = EXPERIMENT.profile.protocol_id

IDENTITY = WorkflowIdentity(repository="fixture/auditor", ref="refs/heads/test-only",
    actor="fixture-owner", workflow_path=".github/workflows/test-fixture.yml",
    workflow_id=1, workflow_name="Fixture workflow", job_key="fixture-job",
    job_name="Fixture job", activation_path="data/fixture-activation.json")


def profile_checkout(directory):
    root = Path(directory)
    paths = [PROFILE_PATH] + [ref["path"] for ref in PROFILE["inputs"].values()]
    for path in paths:
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(PROFILE_ROOT / path, target)
    return root


class LocalMockExperiment:
    """Only local unit tests allow synthetic requests or altered request bytes.

    Production Experiment.validate_identity remains exact and profile-bound.
    """
    def __getattr__(self, name):
        return getattr(EXPERIMENT, name)

    def validate_identity(self, identity):
        if identity["scope"] != "synthetic":
            return EXPERIMENT.validate_identity(identity)
        validator = EXPERIMENT.validators().get(identity["validator_id"])
        require(validator is not None
                and (identity["provider"], identity["model"]) == (validator.provider.id, validator.model.name),
                "journal_model")
        expected = EXPERIMENT.prepare_synthetic(validator.id).identity
        require(all(identity[k] == v for k, v in expected.items() if k != "request_sha256"),
                "journal_identity")


MOCK_EXPERIMENT = LocalMockExperiment()


pilot_validators = EXPERIMENT.validators
baseline = EXPERIMENT.baseline
frozen_tasks = EXPERIMENT.frozen_tasks
prepare = EXPERIMENT.prepare
prepare_review = EXPERIMENT.prepare_review
prepare_synthetic = EXPERIMENT.prepare_synthetic
normalize = EXPERIMENT.normalize
compare = EXPERIMENT.compare
validate_identity = partial(planning.validate_identity, experiment=MOCK_EXPERIMENT)
load_frozen_preparation = EXPERIMENT.load_frozen_preparation
verify_reconstruction = EXPERIMENT.verify_reconstruction
frozen_receipt_views = EXPERIMENT.frozen_receipt_views

RESERVED_TOKENS = EXPERIMENT.profile.policy.reserved_tokens
SPACING_SECONDS = EXPERIMENT.profile.policy.spacing_seconds

make_plan = partial(planning.make_plan, experiment=EXPERIMENT)
candidate_plan = partial(planning.candidate_plan, experiment=EXPERIMENT)
reserve_batch = partial(planning.reserve_batch, experiment=MOCK_EXPERIMENT)
verify_extension = partial(planning.verify_extension, experiment=MOCK_EXPERIMENT)
append_validated_plan = partial(planning.append_validated_plan, experiment=MOCK_EXPERIMENT)
claim_batch = partial(planning.claim_batch, experiment=MOCK_EXPERIMENT)
exact_plan = partial(execution.exact_plan, experiment=EXPERIMENT)
_validate_bundle = partial(publication._validate_bundle, experiment=EXPERIMENT)
validate_frozen_offline_bundle = partial(publication.validate_frozen_offline_bundle, experiment=EXPERIMENT)
validate_live_bundle = partial(publication.validate_live_bundle, experiment=EXPERIMENT,
    identity=IDENTITY)
receipt_lines = partial(publication.receipt_lines, experiment=EXPERIMENT)
candidate_claim = partial(authorization.candidate_claim, experiment=MOCK_EXPERIMENT)
PILOT_STORE_CHECKS = store_checks(EXPERIMENT, IDENTITY)
REPOSITORY, BRANCH, ACTOR = IDENTITY.repository, IDENTITY.ref, IDENTITY.actor
WORKFLOW, JOB, FILE_ACTIVATION = IDENTITY.workflow, IDENTITY.job_key, IDENTITY.activation_path
WORKFLOW_ID, WORKFLOW_NAME, JOB_NAME = IDENTITY.workflow_id, IDENTITY.workflow_name, IDENTITY.job_name
# Test-only, non-existent remote; no test may fetch or write this journal.
INFRASTRUCTURE_FIXTURE = PROFILE_ROOT / "infrastructure.json"
INFRASTRUCTURE_FIXTURE.write_bytes(encode({"schema": "experiment-infrastructure", "version": 1,
    "profile_blob": PROFILE_BLOB, "workflow": asdict(IDENTITY),
    "runtime": {"claim_wait_seconds": 150, "claim_poll_seconds": 3,
        "checkout_git_timeout_seconds": 30,
        "transport": {"connect_timeout_seconds": 10, "request_timeout_seconds": 60}},
    "storage": {"remote": "https://github.com/" + IDENTITY.repository + ".git",
        "ref": "refs/heads/test-only-auditor-fixture", "genesis": "a"*64, "git_timeout_seconds": 45}}))
DEPLOYMENT = DeploymentTrust(INFRASTRUCTURE_FIXTURE, digest(INFRASTRUCTURE_FIXTURE.read_bytes()),
    PROFILE_BLOB, EXPERIMENT.profile.validators[0].provider.key_name)
_, STORAGE, RUNTIME = load_reviewed_infrastructure(DEPLOYMENT)
_run_batch = partial(execution._run_batch, experiment=EXPERIMENT, transport=RUNTIME.transport)
REMOTE, REF, GENESIS = STORAGE.remote, STORAGE.ref, STORAGE.genesis
PROBE_REF = "refs/heads/test-only-auditor-probe"

validate_gate = partial(authorization.validate_gate, identity=IDENTITY, experiment=MOCK_EXPERIMENT)
verify_context = partial(github.verify_context, identity=IDENTITY, deployment=DEPLOYMENT)
verify_activation = partial(authorization.verify_activation, identity=IDENTITY, experiment=EXPERIMENT, deployment=DEPLOYMENT)
verify_claim_readback = partial(authorization.verify_claim_readback, identity=IDENTITY, experiment=MOCK_EXPERIMENT)
plan_from_approval = partial(authorization.plan_from_approval, identity=IDENTITY, experiment=EXPERIMENT)
observe_workflow = partial(github.observe_workflow, identity=IDENTITY)
attach_observed_receipt = partial(publication.attach_observed_receipt, identity=IDENTITY, experiment=EXPERIMENT)
candidate_publication = partial(publication.candidate_publication, identity=IDENTITY, experiment=EXPERIMENT)


def pilot_store(*, remote=REMOTE, genesis=GENESIS, probe=False):
    if probe:
        return GitReservationStore(checks=PILOT_STORE_CHECKS,
            configuration=replace(STORAGE, ref=PROBE_REF, read_only=True))
    if remote == REMOTE:
        return configured_store(configuration=STORAGE, experiment=EXPERIMENT,
            context=ExecutionContext(IDENTITY, STORAGE, "a"*64, DEPLOYMENT, RUNTIME))
    require(isinstance(remote, Path) and remote.is_absolute(), "local_mock_only")
    checks = StoreChecks(validate_identity, reserve_batch, validate_gate,
        partial(publication.validate_bundle, experiment=EXPERIMENT),
        partial(publication.build_bundle, experiment=EXPERIMENT),
        partial(publication.result_pointer, experiment=EXPERIMENT))
    return GitReservationStore(checks=checks, configuration=StoreConfiguration(remote, REF, genesis, STORAGE.git_timeout_seconds))


PROVIDERS = {
    "provider-a": {"endpoint": "https://provider-a.example/v1/chat",
                   "key_name": "PROVIDER_A_API_KEY", "wire_protocol": "chat-completions-reasoning-v1"},
    "provider-b": {"endpoint": "https://provider-b.example/v2/chat",
                   "key_name": "PROVIDER_B_SECRET", "wire_protocol": "chat-completions-zero-cost-v1"},
}
MODELS = {
    "model-a": {"provider_id": "provider-a", "model_name": "fixture/model-a"},
    "model-b": {"provider_id": "provider-b", "model_name": "fixture/model-b"},
}


DECISION = {"relation": "equivalent", "grade_comparison": "same_or_overlapping",
            "rationale": "Both require integer addition.", "wa_components": ["addition"],
            "va_components": ["addition"], "evidence_ids": ["A", "B"]}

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


def _fixture_store(root, *, factory=pilot_store):
    # Git commands use the existing bounded, silent store helper, never a
    # real remote, credentials, checkout, or hooks.
    seed = factory(remote=root, genesis="a"*64)
    seed._git(root, "init", "--bare", "--object-format=sha256")
    blob = seed._git(root, "hash-object", "-w", "--stdin",
                     input_bytes=encode(initial())).decode().strip()
    entries = ["100644 blob "+blob+"\t"+FILE]
    if seed.configuration.profile_blob is not None:
        from auditor.storage.journal import PROFILE_FILE
        pin = seed._git(root, "hash-object", "-w", "--stdin",
            input_bytes=encode({"profile_blob": seed.configuration.profile_blob})).decode().strip()
        entries.append("100644 blob "+pin+"\t"+PROFILE_FILE)
    tree = seed._git(root, "mktree",
        input_bytes=("\n".join(entries)+"\n").encode()).decode().strip()
    genesis = seed._git(root, "commit-tree", tree, "-m", "Local academic rehearsal").decode().strip()
    seed._git(root, "update-ref", seed.ref, genesis)
    return factory(remote=root, genesis=genesis)


class JournalFixture:
    def __init__(self, add_cleanup):
        self.tmp = tempfile.TemporaryDirectory()
        add_cleanup(self.tmp.cleanup)
        self.remote = Path(self.tmp.name)/"journal.git"
        self.remote.mkdir()
        self.store = _fixture_store(self.remote)
        self.genesis = self.store.genesis
        self.p = prepare_synthetic("validator-a")
    def git(self,*args,data=None):
        return subprocess.run(["git","-C",str(self.remote),"-c","user.name=fixture",
            "-c","user.email=fixture@example.invalid",*args],input=data,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True).stdout.decode().strip()
    def commit(self,state,parent=None):
        blob=self.git("hash-object","-w","--stdin",data=encode(state))
        tree=self.git("mktree",data=("100644 blob "+blob+"\treservations.json\n").encode())
        return self.git("commit-tree",tree,* (["-p",parent] if parent else []),"-m","fixture")
    def plan(self,activation="a"):
        return make_plan(activation_id=activation,approval_ref="fixture",revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=[self.p],reservations={self.p.identity["request_sha256"]:10000},
            provider_budgets={"fixture-provider":{"requests":1,"tokens":10000}},rights_ref="fixture")
    def reserve(self,head,activation="a",approved=True):
        return self.store.reserve(self.plan(activation),[self.p],
                                  expected_head=head,publication_approved=approved)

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


APPROVAL_SCHEMA = SCHEMA

class AcademicLiveFixture:
    def __init__(self):
        self.approval={"schema":APPROVAL_SCHEMA,"version":2,"profile_blob":PROFILE_BLOB,
            "activation_id":"unit-test-only",
            "revision":"a"*64,"approved_at":"2026-01-01T00:00:00+00:00",
            "expires_at":"2026-01-01T01:00:00+00:00","owner":ACTOR,
            "rights_ref":"test-rights","account_ref":"test-account","environment_ref":"test-env",
            "paid_budget":0,"requests":EXPERIMENT.profile.policy.max_requests,
            "reserved_tokens":RESERVED_TOKENS,"minute_tokens":EXPERIMENT.profile.policy.minute_tokens,
            "daily_tokens_available":RESERVED_TOKENS,
            "daily_requests_available":EXPERIMENT.profile.policy.max_requests,
            "exclusive_account_window":True,"public_subset_only":True,"publish_normalized_results":True}
        self.now="2026-01-01T00:01:00+00:00"
        self.plan=plan_from_approval(self.approval,now=self.now)
        self.reserved=append_validated_plan(initial(),self.plan,now=self.now)
        self.binding={"run_id":"123","activation_sha":"b"*64,"reservation_commit":"c"*64,
                      "plan_sha256":digest(encode(self.plan))}
        self.run,self.job=self.workflow_records()
        observation=observe_workflow(self.run,self.job,run_id=self.binding["run_id"],
            activation_sha=self.binding["activation_sha"],phase="claim")
        self.claimed=claim_batch(self.reserved,binding=self.binding,nonce="d"*64,
            now="2026-01-01T00:02:00+00:00",observation=observation)
        self.final_run,self.final_job=self.workflow_records(completed=True)
        self.final_observation=observe_workflow(self.final_run,self.final_job,
            run_id=self.binding["run_id"],activation_sha=self.binding["activation_sha"],
            phase="finalize")
        self.batch=self.claimed["batches"][-1]
        self.head="e"*64
        views,_=frozen_receipt_views()
        records=[]
        rows=[]
        for n,a in enumerate(self.plan["attempts"]):
            i=a["identity"]
            rec={"identity":i,"status":"not_run"}
            row={"request_sha256":i["request_sha256"],"provider":i["provider"],
                 "reserved_tokens":a["reserved_tokens"],"status":"pending",
                 "reserved_at":None,"finished_at":None,"receipt":None}
            if n<2:
                usage={"prompt_tokens":10,"completion_tokens":20,"total_tokens":30}
                p=views[i["request_sha256"]]
                rec.update(status="provisional",decision={"relation":"equivalent",
                    "grade_comparison":"same_or_overlapping","rationale":"Unit test data only.",
                    "wa_components":["test"],"va_components":["test"],"evidence_ids":list(p.primary_ids)},
                    usage=usage,response_sha256="f"*64)
                row.update(status="finished",reserved_at=["2026-01-01T00:03:00+00:00","2026-01-01T00:04:03+00:00"][n],
                    finished_at=["2026-01-01T00:03:02+00:00","2026-01-01T00:04:05+00:00"][n],
                    receipt={"status":"provisional","usage":usage,"response_sha256":"f"*64,
                             "reservation_exceeded":False})
            records.append(rec)
            rows.append(row)
        self.runner=result_envelope({"mode":"academic_live","binding":{**self.binding,
            "claim_commit":self.head},"records":records,"ledger":rows,"canonical_changes":0})
    def workflow_records(self, *, completed=False):
        # Synthetic GitHub REST records only; no network or production job.
        status,conclusion=("completed","success") if completed else ("in_progress",None)
        api="https://api.github.com/repos/"+REPOSITORY+"/actions/"
        common={"head_branch":BRANCH.removeprefix("refs/heads/"),
            "head_sha":self.binding["activation_sha"],"run_attempt":1,
            "status":status,"conclusion":conclusion}
        run={**common,"id":123,"repository":{"full_name":REPOSITORY},
            "head_repository":{"full_name":REPOSITORY},"event":"push",
            "path":WORKFLOW.split("/",2)[2].split("@",1)[0],
            "workflow_id":WORKFLOW_ID,"name":WORKFLOW_NAME}
        job={**common,"id":456,"run_id":123,"run_url":api+"runs/123",
            "url":api+"jobs/456","name":JOB_NAME,"workflow_name":WORKFLOW_NAME}
        return run,job

    def observed(self,runner=None):
        lines=receipt_lines(self.runner if runner is None else runner,self.batch,self.head)
        logs="\n".join("2026-01-01T00:10:00.000Z "+line for line in lines)
        return attach_observed_receipt(logs,batch=self.batch,claim_commit=self.head,
            observation=self.final_observation)

    def check_claim_readback(self, **changes):
        args=dict(before=(self.binding["reservation_commit"],self.reserved),
                  after=(self.head,self.claimed),binding=self.binding,
                  nonce="d"*64,now="2026-01-01T00:02:01+00:00",observed_required=True)
        return verify_claim_readback(**{**args,**changes})


def _curl_once(prepared, key, *, run):
    """One bounded POST; never returns raw error text or logs the key.

    No environment lookup or default runner. The trusted caller must
    independently authorize the actual execution context; a test fixture
    callback is not that authority.
    """
    require(prepared.validator == pilot_validators().get(prepared.validator.id)
            and prepared == prepare_synthetic(prepared.validator.id),
            "transport_synthetic_only")
    return _bounded_post(prepared,key,run=run,approved_validator=pilot_validators()[prepared.validator.id], transport=RUNTIME.transport, policy=EXPERIMENT.profile.policy)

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
