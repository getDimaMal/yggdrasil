import subprocess
import tempfile
import unittest
from dataclasses import replace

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


class TestBoundedPost(unittest.TestCase):
    def _setup_transport(self):
        self.ps = fixture_requests()
        self.key = "fixture-not-a-real-key"

    def _setup_historical_transport(self):
        self.ps = [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]
        self.key = "fixture-not-a-real-key"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def post(self, prepared, key, *, run):
        return ExecutionTransportAdapter(run).post(
            prepared,
            key,
            approved_validator=prepared.validator,
            transport=RUNTIME.transport,
            policy=EXPERIMENT.profile.policy,
        )

    def test_isolates_credentials_and_cleans_up(self):
        self._setup_transport()
        for p in self.ps:
            f = CurlFixture(p)
            raw = self.post(p, self.key, run=f)
            self.assertEqual(raw, encode(envelope(p)))
            self.assertEqual(len(f.calls), 1)
            args, kw = f.calls[0]
            self.assertEqual(args[1], "--disable")
            self.assertEqual(args[-1], p.validator.provider.endpoint)
            self.assertEqual(f.request, p.body)
            self.assertEqual(f.request_mode, 0o600)
            self.assertNotIn(self.key, " ".join(args))
            self.assertNotIn(self.key, str(kw["env"]))
            self.assertIn(self.key.encode(), kw["input"])
            self.assertEqual(kw["stderr"], subprocess.DEVNULL)
            self.assertFalse(f.response.exists())
            for flag in (
                "--no-location",
                "--globoff",
                "--noproxy",
                "--max-filesize",
                "--max-time",
                "--retry",
            ):
                self.assertIn(flag, args)

    def test_applies_reviewed_timeouts(self):
        self._setup_transport()
        p = self.ps[0]
        fake = CurlFixture(p)
        ExecutionTransportAdapter(fake).post(
            p,
            self.key,
            approved_validator=p.validator,
            transport=TransportPolicy(2, 17),
            policy=EXPERIMENT.profile.policy,
        )
        args, kwargs = fake.calls[0]
        self.assertEqual(args[args.index("--connect-timeout") + 1], "2")
        self.assertEqual(args[args.index("--max-time") + 1], "17")
        self.assertEqual(kwargs["timeout"], 22)

    def test_enforces_request_and_response_size_limits(self):
        self._setup_transport()
        p = self.ps[0]
        fake = CurlFixture(p)
        with self.assertRaisesRegex(ValidationError, "request_size"):
            ExecutionTransportAdapter(fake).post(
                p,
                self.key,
                approved_validator=p.validator,
                transport=RUNTIME.transport,
                policy=replace(EXPERIMENT.profile.policy, max_request_bytes=len(p.body) - 1),
            )
        self.assertEqual(fake.calls, [])
        fake = CurlFixture(p, body=b"x" * 257)
        with self.assertRaisesRegex(ValidationError, "response_size"):
            ExecutionTransportAdapter(fake).post(
                p,
                self.key,
                approved_validator=p.validator,
                transport=RUNTIME.transport,
                policy=replace(EXPERIMENT.profile.policy, max_response_bytes=256),
            )
        args, _ = fake.calls[0]
        self.assertEqual(args[args.index("--max-filesize") + 1], "256")

    def test_rejects_old_curl_and_key_injection(self):
        self._setup_transport()
        p = self.ps[0]
        f = CurlFixture(p, version=b"curl 8.3.0")
        with self.assertRaisesRegex(ValidationError, "curl_version"):
            self.post(p, self.key, run=f)
        with self.assertRaisesRegex(ValidationError, "transport_key"):
            self.post(p, "invalid\nurl = x", run=f)
        self.assertEqual(f.calls, [])

    def test_rejects_unapproved_model_or_destination(self):
        self._setup_transport()
        p = self.ps[0]
        f = CurlFixture(p)
        changed = replace(
            p,
            validator=replace(
                p.validator, model=replace(p.validator.model, name="unreviewed/model")
            ),
        )
        with self.assertRaisesRegex(ValidationError, "transport_provider"):
            ExecutionTransportAdapter(f).post(
                changed,
                self.key,
                approved_validator=p.validator,
                transport=RUNTIME.transport,
                policy=EXPERIMENT.profile.policy,
            )
        for field, value in (
            ("endpoint", "https://invalid.example"),
            ("credential_ref", "OTHER_API_KEY"),
        ):
            v = replace(p.validator, provider=replace(p.validator.provider, **{field: value}))
            with self.assertRaisesRegex(ValidationError, "transport_provider"):
                ExecutionTransportAdapter(f).post(
                    replace(p, validator=v),
                    self.key,
                    approved_validator=p.validator,
                    transport=RUNTIME.transport,
                    policy=EXPERIMENT.profile.policy,
                )
        self.assertEqual(f.calls, [])

    def test_never_retries_uncertain_outcomes(self):
        self._setup_historical_transport()
        # The real wire adapter performs at most one HTTP attempt per call.
        # The real batch executor's stop-on-uncertainty behavior is checked
        # by the execution/integration and full reconstruction rehearsals.
        p = self.ps[0]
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
            with self.subTest(reason=reason, kwargs=list(kwargs)):
                f = CurlFixture(p, **kwargs)
                with self.assertRaisesRegex(ValidationError, reason):
                    post_synthetic(p, self.key, run=f)
                self.assertEqual(len(f.calls), 1)


class TestTransportHTTPError(unittest.TestCase):
    def test_init_exposes_only_numeric_status(self):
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
            with self.assertRaises(TransportHTTPError) as caught:
                ExecutionTransportAdapter(fixture).post(
                    p,
                    "fixture-only",
                    approved_validator=p.validator,
                    transport=RUNTIME.transport,
                    policy=EXPERIMENT.profile.policy,
                )
            self.assertEqual(str(caught.exception), reason)
            self.assertEqual(caught.exception.http_status, status)
            self.assertNotIn("private error text", repr(caught.exception))
            self.assertEqual(len(fixture.calls), 1)

    def test_init_rejects_invalid_status(self):
        for status in (200, 0, 600, True, "400"):
            with self.assertRaisesRegex(ValidationError, "transport_http_status"):
                TransportHTTPError(status)
