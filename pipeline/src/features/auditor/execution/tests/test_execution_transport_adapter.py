import subprocess
from dataclasses import replace

import pytest
from features.auditor.auditor_utils import ValidationError, digest, encode
from features.auditor.execution.execution_transport_adapter import (
    ExecutionTransportAdapter,
    TransportHTTPError,
)
from features.auditor.models.catalog_model import parse_catalog, resolve_validator
from features.auditor.models.infrastructure_model import TransportPolicy
from features.auditor.models.request_model import PreparedRequest
from features.auditor.models.wire_protocol import RESPONSE_LIMIT
from features.auditor.tests.fixtures import (
    EXPERIMENT,
    MODELS,
    PROVIDERS,
    RUNTIME,
    CurlFixture,
    envelope,
    post_synthetic,
)


def fixture_requests():
    catalog = parse_catalog(PROVIDERS, MODELS)
    result = []
    for model_id in catalog[1]:
        validator = resolve_validator(
            *catalog,
            validator_id="validator-" + model_id,
            model_id=model_id,
            protocol_id="fixture-protocol",
            max_output_tokens=500,
            reasoning_effort="low" if model_id == "model-a" else None,
        )
        body = encode({"model": validator.model.name, "fixture": True})
        result.append(
            PreparedRequest(
                validator,
                "fixture-task",
                "synthetic",
                "",
                "",
                digest(b"fixture-protocol"),
                digest(b"fixture-payload"),
                ("A", "B"),
                ("A", "B"),
                body,
            )
        )
    return result


@pytest.fixture
def prepared():
    return fixture_requests()


@pytest.fixture
def historical_requests():
    return [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]


@pytest.fixture
def key():
    return "fixture-not-a-real-key"


def post(prepared, key, *, run):
    return ExecutionTransportAdapter(run).post(
        prepared,
        key,
        approved_validator=prepared.validator,
        transport=RUNTIME.transport,
        policy=EXPERIMENT.profile.policy,
    )


def test_isolates_credentials_and_cleans_up(prepared, key):
    for p in prepared:
        f = CurlFixture(p)
        raw = post(p, key, run=f)
        assert raw == encode(envelope(p))
        assert len(f.calls) == 1
        args, kw = f.calls[0]
        assert args[1] == "--disable"
        assert args[-1] == p.validator.provider.endpoint
        assert f.request == p.body
        assert f.request_mode == 0o600
        assert key not in " ".join(args)
        assert key not in str(kw["env"])
        assert key.encode() in kw["input"]
        assert kw["stderr"] == subprocess.DEVNULL
        assert not f.response.exists()
        for flag in (
            "--no-location",
            "--globoff",
            "--noproxy",
            "--max-filesize",
            "--max-time",
            "--retry",
        ):
            assert flag in args


def test_applies_reviewed_timeouts(prepared, key):
    p = prepared[0]
    fake = CurlFixture(p)
    ExecutionTransportAdapter(fake).post(
        p,
        key,
        approved_validator=p.validator,
        transport=TransportPolicy(2, 17),
        policy=EXPERIMENT.profile.policy,
    )
    args, kwargs = fake.calls[0]
    assert args[args.index("--connect-timeout") + 1] == "2"
    assert args[args.index("--max-time") + 1] == "17"
    assert kwargs["timeout"] == 22


def test_enforces_request_and_response_size_limits(prepared, key):
    p = prepared[0]
    fake = CurlFixture(p)
    with pytest.raises(ValidationError, match="request_size"):
        ExecutionTransportAdapter(fake).post(
            p,
            key,
            approved_validator=p.validator,
            transport=RUNTIME.transport,
            policy=replace(EXPERIMENT.profile.policy, max_request_bytes=len(p.body) - 1),
        )
    assert fake.calls == []
    fake = CurlFixture(p, body=b"x" * 257)
    with pytest.raises(ValidationError, match="response_size"):
        ExecutionTransportAdapter(fake).post(
            p,
            key,
            approved_validator=p.validator,
            transport=RUNTIME.transport,
            policy=replace(EXPERIMENT.profile.policy, max_response_bytes=256),
        )
    args, _ = fake.calls[0]
    assert args[args.index("--max-filesize") + 1] == "256"


def test_rejects_old_curl_and_key_injection(prepared, key):
    p = prepared[0]
    f = CurlFixture(p, version=b"curl 8.3.0")
    with pytest.raises(ValidationError, match="curl_version"):
        post(p, key, run=f)
    with pytest.raises(ValidationError, match="transport_key"):
        post(p, "invalid\nurl = x", run=f)
    assert f.calls == []


def test_rejects_unapproved_model_or_destination(prepared, key):
    p = prepared[0]
    f = CurlFixture(p)
    changed = replace(
        p,
        validator=replace(
            p.validator, model=replace(p.validator.model, name="unreviewed/model")
        ),
    )
    with pytest.raises(ValidationError, match="transport_provider"):
        ExecutionTransportAdapter(f).post(
            changed,
            key,
            approved_validator=p.validator,
            transport=RUNTIME.transport,
            policy=EXPERIMENT.profile.policy,
        )
    for field, value in (
        ("endpoint", "https://invalid.example"),
        ("credential_ref", "OTHER_API_KEY"),
    ):
        v = replace(p.validator, provider=replace(p.validator.provider, **{field: value}))
        with pytest.raises(ValidationError, match="transport_provider"):
            ExecutionTransportAdapter(f).post(
                replace(p, validator=v),
                key,
                approved_validator=p.validator,
                transport=RUNTIME.transport,
                policy=EXPERIMENT.profile.policy,
            )
    assert f.calls == []


def test_never_retries_uncertain_outcomes(historical_requests, key, subtests):
    # The real wire adapter performs at most one HTTP attempt per call.
    # The real batch executor's stop-on-uncertainty behavior is checked
    # by the execution/integration and full reconstruction rehearsals.
    p = historical_requests[0]
    for kwargs, reason in [
        ({"timeout": True}, "transport_unknown_outcome"),
        ({"returncode": 28}, "transport_unknown_outcome"),
        ({"returncode": 63}, "response_size"),
        ({"status": b"429"}, "unavailable"),
        ({"status": b"503"}, "unavailable"),
        ({"status": b"302"}, "http_error"),
        ({"status": b"403"}, "http_error"),
        ({"body": b"x" * (RESPONSE_LIMIT + 1)}, "response_size"),
    ]:
        with subtests.test(reason=reason, kwargs=list(kwargs)):
            f = CurlFixture(p, **kwargs)
            with pytest.raises(ValidationError, match=reason):
                post_synthetic(p, key, run=f)
            assert len(f.calls) == 1


def test_init_exposes_only_numeric_status():
    p = fixture_requests()[0]
    for status, reason in (
        (400, "http_error"),
        (401, "http_error"),
        (403, "http_error"),
        (404, "http_error"),
        (429, "unavailable"),
        (503, "unavailable"),
        (302, "http_error"),
    ):
        fixture = CurlFixture(p, status=str(status).encode(), body=b"private error text")
        with pytest.raises(TransportHTTPError) as caught:
            ExecutionTransportAdapter(fixture).post(
                p,
                "fixture-only",
                approved_validator=p.validator,
                transport=RUNTIME.transport,
                policy=EXPERIMENT.profile.policy,
            )
        assert str(caught.value) == reason
        assert caught.value.http_status == status
        assert "private error text" not in repr(caught.value)
        assert len(fixture.calls) == 1


def test_init_rejects_invalid_status():
    for status in (200, 0, 600, True, "400"):
        with pytest.raises(ValidationError, match="transport_http_status"):
            TransportHTTPError(status)
