from copy import deepcopy
from functools import partial

import pytest
from features.auditor.auditor_utils import ValidationError, digest, encode
from features.auditor.execution import execution_publication_service as publication
from features.auditor.tests.fixtures import EXPERIMENT, IDENTITY, ExecutionFixture, reviewed_journal
from pipeline_composition import compose_github, compose_publication


@pytest.fixture
def execution():
    return ExecutionFixture()


@pytest.fixture
def publication_service():
    return compose_publication()


def test_binds_authenticated_delivery_and_pointer(execution, publication_service):
    bundle = execution.observe_runner(execution.runner)

    assert bundle == execution.observed()
    assert (bundle["schema"], bundle["version"]) == ("execution-results", 2)
    assert all(
        line.startswith("AUDITOR-LIVE-RECEIPT ")
        for line in publication.encode_runner_receipt(
            execution.runner,
            execution.batch,
            execution.head,
            experiment=EXPERIMENT,
        )
    )
    totals = publication_service.validate_live_bundle(
        bundle, execution.batch, execution.head, experiment=EXPERIMENT, identity=IDENTITY
    )
    assert (totals["provisional"], totals["not_run"]) == (2, 10)
    state, pointer = publication_service.build_publication(
        execution.claimed,
        execution.head,
        bundle,
        now="2026-01-01T00:10:00+00:00",
        experiment=EXPERIMENT,
        identity=IDENTITY,
    )
    assert state["batches"][-1]["result"] == pointer
    assert pointer["bundle_sha256"] == digest(encode(bundle))
    assert (
        reviewed_journal().checks.result(bundle, execution.batch, execution.head) == totals
    )


def test_enforces_runner_and_observed_result_limits(execution, publication_service):
    from dataclasses import replace

    from features.auditor.execution.execution_publication_service import validate_runner_bundle
    from features.auditor.tests.fixtures import EXPERIMENT, IDENTITY

    runner = execution.runner
    bundle = execution.observed()

    def limited(size):
        return replace(
            EXPERIMENT,
            profile=replace(
                EXPERIMENT.profile,
                policy=replace(EXPERIMENT.profile.policy, max_result_bytes=size),
            ),
        )

    with pytest.raises(ValidationError, match="result_size"):
        validate_runner_bundle(
            runner,
            execution.batch,
            execution.head,
            experiment=limited(len(encode(runner)) - 1),
        )
    with pytest.raises(ValidationError, match="result_size"):
        publication_service.validate_live_bundle(
            bundle,
            execution.batch,
            execution.head,
            experiment=limited(len(encode(bundle)) - 1),
            identity=IDENTITY,
        )


def test_rejects_untrusted_modes_and_spacing(execution):
    for mode in ("rehearsal", "mock"):
        with pytest.raises(ValidationError):
            execution.observe_runner(dict(execution.runner, mode=mode))
    altered = deepcopy(execution.runner)
    altered["ledger"][1]["reserved_at"] = "2026-01-01T00:04:02+00:00"
    with pytest.raises(ValidationError, match="result_live_spacing"):
        execution.observe_runner(altered)
    altered = deepcopy(execution.runner)
    altered["records"][0]["decision"]["rationale"] = "OFFLINE FIXTURE ONLY"
    with pytest.raises(ValidationError, match="result_fixture_marker"):
        execution.observe_runner(altered)


def test_requires_completion_before_expiry(execution, publication_service, subtests):
    # The final attempted request may start within the window but finish
    # at or after its expiry. Neither case may be published as live.
    for finished_at in ("2026-01-01T01:00:00+00:00", "2026-01-01T01:00:00.000001+00:00"):
        with subtests.test(finished_at=finished_at):
            altered = deepcopy(execution.runner)
            altered["ledger"][1]["finished_at"] = finished_at
            with pytest.raises(ValidationError, match="result_live_expiry"):
                execution.observe_runner(altered)
            # Unknown outcomes must not bypass the deadline either.
            altered["records"][1] = {
                "identity": altered["records"][1]["identity"],
                "status": "transport_unknown_outcome",
            }
            altered["ledger"][1].update(
                status="unknown",
                receipt={
                    "status": "transport_unknown_outcome",
                    "usage": None,
                    "response_sha256": None,
                    "reservation_exceeded": False,
                },
            )
            with pytest.raises(ValidationError, match="result_live_expiry"):
                execution.observe_runner(altered)
    valid = deepcopy(execution.runner)
    valid["ledger"][1]["finished_at"] = "2026-01-01T00:59:59.999999+00:00"
    assert (
        publication_service.validate_live_bundle(
            execution.observe_runner(valid),
            execution.batch,
            execution.head,
            experiment=EXPERIMENT,
            identity=IDENTITY,
        )["provisional"]
        == 2
    )


def test_rejects_untrusted_origin_fields(execution, publication_service, subtests):
    for key, value in (
        ("workflow", "other"),
        ("job", "verify"),
        ("run_attempt", 2),
        ("run_attempt", True),
        ("job_id", "0"),
        ("receipt_sha256", "f" * 64),
        ("execution_authorized", True),
    ):
        bundle = execution.observed()
        bundle["origin"][key] = value
        with subtests.test(field=key, value=value), pytest.raises(ValidationError):
            publication_service.validate_live_bundle(
                bundle,
                execution.batch,
                execution.head,
                experiment=EXPERIMENT,
                identity=IDENTITY,
            )


def test_rejects_unobserved_claim(execution, publication_service):
    state = deepcopy(execution.claimed)
    batch = state["batches"][-1]
    del batch["claim"]["observation"]
    bundle = execution.observed()
    for validate in (
        partial(
            publication_service.validate_live_bundle, experiment=EXPERIMENT, identity=IDENTITY
        ),
        reviewed_journal().checks.result,
    ):
        with pytest.raises(ValidationError, match="controller_observation"):
            validate(bundle, batch, execution.head)
    with pytest.raises(ValidationError, match="controller_observation"):
        publication_service.build_publication(
            state,
            execution.head,
            bundle,
            now="2026-01-01T00:10:00+00:00",
            experiment=EXPERIMENT,
            identity=IDENTITY,
        )
    with pytest.raises(ValidationError, match="controller_observation"):
        execution.check_claim_readback(after=(execution.head, state))


def test_rejects_unsupported_receipt_format(execution, publication_service):
    original = execution.observed()
    runner = {k: v for k, v in original.items() if k not in ("origin", "version")}
    runner["schema"] = "unsupported-execution-results"
    invalid = {
        **runner,
        "origin": dict(original["origin"], receipt_sha256=digest(encode(runner))),
    }
    with pytest.raises(ValidationError, match="result_schema"):
        reviewed_journal().checks.result(invalid, execution.batch, execution.head)
    with pytest.raises(ValidationError, match="result_schema"):
        publication_service.build_publication(
            execution.claimed,
            execution.head,
            invalid,
            now="2026-01-01T00:10:00+00:00",
            experiment=EXPERIMENT,
            identity=IDENTITY,
        )
    with pytest.raises(ValidationError, match="result_schema"):
        publication.encode_runner_receipt(
            runner, execution.batch, execution.head, experiment=EXPERIMENT
        )
    from features.auditor.execution.github_adapter import encode_receipt_lines

    with pytest.raises(ValidationError, match="result_schema"):
        publication_service.attach_observed_receipt(
            "\n".join(encode_receipt_lines(runner)),
            batch=execution.batch,
            claim_commit=execution.head,
            observation=execution.final_observation,
            experiment=EXPERIMENT,
            identity=IDENTITY,
        )


def test_rejects_changed_run_id(execution, publication_service):
    bundle = execution.observed()
    bundle["origin"]["run_id"] = "124"
    with pytest.raises(ValidationError):
        publication_service.validate_live_bundle(
            bundle,
            execution.batch,
            execution.head,
            experiment=EXPERIMENT,
            identity=IDENTITY,
        )


def test_rejects_changed_job(execution, publication_service):
    job = dict(
        execution.final_job,
        id=457,
        url=execution.final_job["url"].replace("/456", "/457"),
    )
    other = compose_github().observe_workflow(
        execution.final_run,
        job,
        run_id=execution.binding["run_id"],
        activation_sha=execution.binding["activation_sha"],
        phase="finalize",
        identity=IDENTITY,
    )
    with pytest.raises(ValidationError, match="controller_observed_job_changed"):
        publication_service.attach_observed_receipt(
            "\n".join(
                publication.encode_runner_receipt(
                    execution.runner,
                    execution.batch,
                    execution.head,
                    experiment=EXPERIMENT,
                )
            ),
            batch=execution.batch,
            claim_commit=execution.head,
            observation=other,
            experiment=EXPERIMENT,
            identity=IDENTITY,
        )


def test_requires_current_schema_and_modes(execution, subtests):
    missing = dict(execution.runner)
    del missing["version"]
    invalid = [
        missing,
        dict(execution.runner, schema="unknown"),
        dict(execution.runner, extra=True),
    ]
    invalid += [dict(execution.runner, version=v) for v in (0, 1, 3, True, "2", None)]
    for runner in invalid:
        with (
            subtests.test(version=runner.get("version")),
            pytest.raises(ValidationError, match="result_schema"),
        ):
            publication.encode_runner_receipt(
                runner, execution.batch, execution.head, experiment=EXPERIMENT
            )
    for mode in ("offline_mock", "academic_offline_rehearsal", "academic_live"):
        with (
            subtests.test(mode=mode),
            pytest.raises(ValidationError, match="result_mock_only"),
        ):
            publication.encode_runner_receipt(
                dict(execution.runner, mode=mode),
                execution.batch,
                execution.head,
                experiment=EXPERIMENT,
            )
