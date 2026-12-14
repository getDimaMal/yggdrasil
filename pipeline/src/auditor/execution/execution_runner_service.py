"""
One-shot academic runner. Only the exact reviewed owner push may enter.

A trusted external controller must reserve all attempts and atomically claim
this actual run. No GitHub write credential enters the runner. The only
provider key is read from stdin AFTER all checks. A lost run is never retried.
"""

import json
import math
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from auditor.auditor_utils import ValidationError, encode, require, utc
from auditor.models.context import ExecutionContext
from auditor.models.infrastructure import RuntimePolicy
from auditor.models.receipts import result_envelope

from .execution_publication_service import encode_runner_receipt
from .execution_transport_adapter import KEY_PATTERN, ExecutionTransportAdapter

# Only reviewed, constant diagnostic codes may leave the runner. Never
# serialize arbitrary exception messages, tracebacks, paths or provider data.
SAFE_FAILURE_CODES = frozenset(
    {
        "git_operation_unknown",
        "git_operation_rejected",
        "store_head_changed",
        "store_history",
        "store_tree",
        "store_profile_binding",
        "store_encoding",
        "gate_journal_head",
        "academic_claim_timeout",
        "academic_claim_missing",
        "academic_claim_head",
        "academic_claim_transition",
        "academic_claim_binding",
        "academic_claim_expired",
        "academic_claim_changed",
        "controller_observation",
        "controller_observed_job",
        "academic_execution_window",
        "curl_version",
        "runtime_context",
        "runtime_credential_environment",
        "execution_revision",
        "transport_key",
        "academic_plan_binding",
        "plan_binding",
        "approval_expired",
        "attempt_already_reserved",
        "unapproved_request",
        "invalid_usage",
        "result_size",
        "result_coverage",
        "result_binding",
        "result_identity",
        "result_time",
        "result_live_expiry",
        "result_live_spacing",
        "result_sequence",
    }
)


@contextmanager
def _phase(name, diagnose):
    if diagnose is not None:
        diagnose(f"AUDITOR-RUNNER-PHASE {name} started")
    try:
        yield
    except Exception as exc:
        code = "unexpected_error"
        if isinstance(exc, ValidationError):
            code = "validation_failed"
            if type(exc) is ValidationError and len(exc.args) == 1:
                value = exc.args[0]
                if type(value) is str and value in SAFE_FAILURE_CODES:
                    code = value
        if diagnose is not None:
            diagnose(f"AUDITOR-RUNNER-PHASE {name} failed {code}")
        raise
    else:
        if diagnose is not None:
            diagnose(f"AUDITOR-RUNNER-PHASE {name} completed")


def _wait_for_claim(
    store,
    before,
    binding,
    *,
    identity,
    authorization,
    runtime,
    clock=time.monotonic,
    sleep=time.sleep,
):
    require(type(runtime) is RuntimePolicy, "runtime_claim_policy")
    start = clock()
    require(math.isfinite(start), "academic_claim_timeout")
    deadline = start + runtime.claim_wait_seconds
    last = start

    def remaining():
        nonlocal last
        now = clock()
        require(math.isfinite(now) and last <= now < deadline, "academic_claim_timeout")
        last = now
        return deadline - now

    while True:
        remaining()
        try:
            after = store.read()
        except ValidationError as exc:
            # Publication may occur between fetch and the remote-head check.
            # Discard the inconsistent snapshot, never accept it or retry a write.
            # Only this specific read conflict is recoverable while awaiting claim.
            if type(exc) is not ValidationError or exc.args != ("store_head_changed",):
                raise
            after = None
        remaining()
        pending = (binding["activation_sha"], before[1])
        if after is None or after == pending:
            delay = min(runtime.claim_poll_seconds, remaining())
            previous = last
            sleep(delay)
            require(clock() >= previous + delay, "academic_claim_timeout")
            continue
        require(bool(after[1]["batches"]), "academic_claim_missing")
        c = after[1]["batches"][-1].get("claim")
        require(isinstance(c, dict), "academic_claim_missing")
        receipt = authorization.verify_claim_readback(
            before=before,
            after=after,
            binding=binding,
            nonce=c["nonce"],
            observed_required=True,
            identity=identity,
        )
        remaining()
        return after, receipt


class ExecutionRunnerService:
    """Orchestrate reviewed admission, claim, execution and receipt delivery."""

    def __init__(
        self,
        experiment,
        execution,
        authorization,
        *,
        compose_store,
        max_config_bytes,
        review_profile,
    ):
        self._experiment = experiment
        self._execution = execution
        self._authorization = authorization
        self._compose_store = compose_store
        self._max_config_bytes = max_config_bytes
        self._review_profile = review_profile

    def preflight(self, plan, prepared, *, transport, deployment):
        """Check deterministic and mutable execution prerequisites without credentials."""
        self._execution.verify_plan(plan, prepared)
        require(
            (utc(plan["expires_at"]) - datetime.now(timezone.utc)).total_seconds()
            >= self._experiment.profile.policy.max_batch_seconds,
            "academic_execution_window",
        )
        self._review_profile(self._experiment, deployment)
        approved = {}
        validators = self._experiment.validators()
        for p in prepared:
            v = validators.get(p.validator.id)
            require(p.validator == v, "active_validator_configuration")
            approved[p.identity["request_sha256"]] = v
        transport.check_version()
        require(
            (utc(plan["expires_at"]) - datetime.now(timezone.utc)).total_seconds()
            >= self._experiment.profile.policy.max_batch_seconds,
            "academic_execution_window",
        )
        return approved

    def admit_activation(
        self,
        *,
        context,
        env,
        read_checkout,
        read_activation,
        read_event,
    ):
        """Verify exact pins, owner event and durable reservation without credentials."""
        require(type(context) is ExecutionContext, "execution_context_missing")
        store = self._compose_store(context=context, experiment=self._experiment)
        identity = context.identity
        config = read_activation(identity.activation_path)
        require(0 < len(config) <= self._max_config_bytes, "academic_activation_config")
        obj = json.loads(config)
        require(
            isinstance(obj, dict) and set(obj) == {"approval", "plan", "reservation_commit"},
            "academic_activation_config",
        )
        approval = obj["approval"]
        plan = self._authorization.plan_from_approval(approval, identity=identity)
        require(plan["revision"] == context.reviewed_revision, "execution_revision")
        require(encode(plan) == encode(obj["plan"]), "owner_approval_plan")
        event = read_event(env["GITHUB_EVENT_PATH"])
        checkout = read_checkout()
        before = store.read_reservation(obj["reservation_commit"], activation_sha=checkout["head"])
        binding = self._authorization.verify_activation(
            plan=plan,
            snapshot=before,
            config=config,
            env=env,
            raw_event=event,
            **checkout,
            approval=approval,
            identity=identity,
            deployment=context.deployment,
        )
        return store, plan, before, binding

    def run(
        self,
        *,
        context,
        source_stream,
        verify_node,
        env,
        read_checkout,
        read_activation,
        read_event,
        read_key,
        emit,
        transport_run,
        clock,
        sleep,
        diagnose=None,
    ):
        transport = ExecutionTransportAdapter(transport_run)
        with _phase("admission", diagnose):
            store, plan, before, binding = self.admit_activation(
                context=context,
                env=env,
                read_checkout=read_checkout,
                read_activation=read_activation,
                read_event=read_event,
            )
            identity = context.identity
            report, prepared = self._experiment.reconstruct(source_stream, verify_node)
            self._experiment.verify_reconstruction(report)
            self.preflight(
                plan,
                prepared,
                transport=transport,
                deployment=context.deployment,
            )
            # Exclusive marker for this job; never recover/re-enter even if the
            # process dies before creating the SQLite ledger.
            work = Path(env["RUNNER_TEMP"]) / ("auditor-live-" + binding["run_id"])
            work.mkdir(mode=0o700, exist_ok=False)
        with _phase("claim_wait", diagnose):
            emit("AUDITOR-CLAIM-READY " + encode(binding).decode())
            after, claim = _wait_for_claim(
                store,
                before,
                binding,
                identity=identity,
                clock=clock,
                sleep=sleep,
                authorization=self._authorization,
                runtime=context.runtime,
            )
        with _phase("claim_verification", diagnose):
            require(store.read() == after, "academic_claim_changed")
            require(
                (utc(plan["expires_at"]) - datetime.now(timezone.utc)).total_seconds()
                >= self._experiment.profile.policy.max_batch_seconds,
                "academic_execution_window",
            )
            approved = self.preflight(
                plan,
                prepared,
                transport=transport,
                deployment=context.deployment,
            )
            require(store.read() == after, "academic_claim_changed")
            require(
                (utc(plan["expires_at"]) - datetime.now(timezone.utc)).total_seconds()
                >= self._experiment.profile.policy.max_batch_seconds,
                "academic_execution_window",
            )
        with _phase("credential", diagnose):
            # Shell passes the one named secret through stdin, not argv or env.
            raw = read_key()
            key = raw.decode("ascii")
            require(KEY_PATTERN.fullmatch(key), "transport_key")
        with _phase("execution", diagnose):
            result = self._execution.execute_batch(
                plan,
                prepared,
                {**binding, "claim_commit": claim["claim_commit"]},
                work / "attempts.sqlite3",
                post=lambda p: transport.post(
                    p,
                    key,
                    approved_validator=approved[p.identity["request_sha256"]],
                    transport=context.runtime.transport,
                    policy=self._experiment.profile.policy,
                ),
                clock=clock,
                sleep=sleep,
                mode="live",
                transport=context.runtime.transport,
            )
        with _phase("receipt", diagnose):
            bundle = result_envelope(result)
            for line in encode_runner_receipt(
                bundle, after[1]["batches"][-1], after[0], experiment=self._experiment
            ):
                emit(line)
