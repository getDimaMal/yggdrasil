from dataclasses import replace
from datetime import datetime,timedelta,timezone
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest

from auditor.tests.fixtures import pilot_validators, prepare_synthetic, RUNTIME
from auditor.models.infrastructure import TransportPolicy
from auditor.models.integrity import ValidationError
from auditor.models.wire import RESPONSE_LIMIT
from auditor.models.requests import PreparedRequest
from auditor.models.integrity import encode
from auditor.tests.fixtures import build_plan
from auditor.adapters.transport import _bounded_post, TransportHTTPError
from auditor.tests.fixtures import _curl_once, CurlFixture, EXPERIMENT
from auditor.storage.ledger import AttemptLedger
from auditor.services.execution import verify_plan
import tempfile
from auditor.tests.fixtures import envelope
from auditor.tests.fixtures import PROVIDERS, MODELS
from auditor.models.catalog import parse_catalog, resolve_validator
from auditor.models.integrity import digest

def fixture_requests():
    catalog = parse_catalog(PROVIDERS, MODELS)
    result = []
    for model_id in catalog[1]:
        validator = resolve_validator(*catalog, validator_id="validator-" + model_id,
            model_id=model_id, protocol_id="fixture-protocol", max_output_tokens=500,
             reasoning_effort="low" if model_id == "model-a" else None)
        body = encode({"model": validator.model.name, "fixture": True})
        result.append(PreparedRequest(validator, "fixture-task", "synthetic", "", "",
            digest(b"fixture-protocol"), digest(b"fixture-payload"), ("A", "B"),
            ("A", "B"), body))
    return result


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.ps = fixture_requests()
        self.key = "fixture-not-a-real-key"

    def post(self, prepared, key, *, run):
        return _bounded_post(prepared, key, run=run, approved_validator=prepared.validator, transport=RUNTIME.transport, policy=EXPERIMENT.profile.policy)

    def test_exact_post_secret_isolation_and_cleanup(self):
        for p in self.ps:
            f=CurlFixture(p)
            raw=self.post(p,self.key,run=f)
            self.assertEqual(raw,encode(envelope(p)))
            self.assertEqual(len(f.calls),1)
            args,kw=f.calls[0]
            self.assertEqual(args[1],"--disable")
            self.assertEqual(args[-1],p.validator.provider.endpoint)
            self.assertEqual(f.request,p.body)
            self.assertEqual(f.request_mode,0o600)
            self.assertNotIn(self.key," ".join(args))
            self.assertNotIn(self.key,str(kw["env"]))
            self.assertIn(self.key.encode(),kw["input"])
            self.assertEqual(kw["stderr"],subprocess.DEVNULL)
            self.assertFalse(f.response.exists())
            for flag in ("--no-location","--globoff","--noproxy","--max-filesize","--max-time","--retry"):
                self.assertIn(flag,args)
    def test_reviewed_timeout_values_reach_curl(self):
        p = self.ps[0]
        fake = CurlFixture(p)
        _bounded_post(p, self.key, run=fake, approved_validator=p.validator,
                      transport=TransportPolicy(2, 17), policy=EXPERIMENT.profile.policy)
        args, kwargs = fake.calls[0]
        self.assertEqual(args[args.index("--connect-timeout")+1], "2")
        self.assertEqual(args[args.index("--max-time")+1], "17")
        self.assertEqual(kwargs["timeout"], 22)

    def test_profile_size_limits_are_applied_before_and_during_transport(self):
        p = self.ps[0]
        fake = CurlFixture(p)
        with self.assertRaisesRegex(ValidationError, "request_size"):
            _bounded_post(p, self.key, run=fake, approved_validator=p.validator,
                transport=RUNTIME.transport, policy=replace(EXPERIMENT.profile.policy,
                                                           max_request_bytes=len(p.body)-1))
        self.assertEqual(fake.calls, [])
        fake = CurlFixture(p, body=b"x"*257)
        with self.assertRaisesRegex(ValidationError, "response_size"):
            _bounded_post(p, self.key, run=fake, approved_validator=p.validator,
                transport=RUNTIME.transport, policy=replace(EXPERIMENT.profile.policy,
                                                           max_response_bytes=256))
        args, _ = fake.calls[0]
        self.assertEqual(args[args.index("--max-filesize")+1], "256")

    def test_old_curl_or_key_injection_blocked(self):
        p=self.ps[0]
        f=CurlFixture(p,version=b"curl 8.3.0")
        with self.assertRaisesRegex(ValidationError,"curl_version"):
            self.post(p,self.key,run=f)
        with self.assertRaisesRegex(ValidationError,"transport_key"):
            self.post(p,"invalid\nurl = x",run=f)
        self.assertEqual(f.calls,[])
    def test_wire_primitive_rejects_unapproved_model_or_destination(self):
        p = self.ps[0]
        f = CurlFixture(p)
        changed = replace(p, validator=replace(p.validator,
            model=replace(p.validator.model, name="unreviewed/model")))
        with self.assertRaisesRegex(ValidationError, "transport_provider"):
            _bounded_post(changed, self.key, run=f, approved_validator=p.validator, transport=RUNTIME.transport, policy=EXPERIMENT.profile.policy)
        for field, value in (("endpoint", "https://invalid.example"),
                             ("credential_ref", "OTHER_API_KEY")):
            v = replace(p.validator, provider=replace(p.validator.provider, **{field:value}))
            with self.assertRaisesRegex(ValidationError, "transport_provider"):
                _bounded_post(replace(p, validator=v), self.key, run=f, approved_validator=p.validator, transport=RUNTIME.transport, policy=EXPERIMENT.profile.policy)
        self.assertEqual(f.calls, [])


class HistoricalTransportTests(unittest.TestCase):
    def setUp(self):
        self.ps = [prepare_synthetic(n) for n in pilot_validators()]
        self.key = "fixture-not-a-real-key"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def plan(self, ps, caps=None, *, tokens=10000):
        totals = {}
        for p in ps:
            c = totals.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            c["requests"] += 1
            c["tokens"] += tokens
        return build_plan(activation_id="transport-fixture", approval_ref="fixture",
            rights_ref="fixture", revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=ps, reservations={p.identity["request_sha256"]:tokens for p in ps},
            provider_budgets=totals if caps is None else caps)

    def test_unknown_outcomes_never_retry(self):
        # The real wire adapter performs at most one HTTP attempt per call.
        # The real batch executor's stop-on-uncertainty behavior is checked
        # by the execution/integration and full reconstruction rehearsals.
        p = self.ps[0]
        for kwargs,reason in [({"timeout":True},"transport_unknown_outcome"),
            ({"returncode":28},"transport_unknown_outcome"),
            ({"returncode":63},"response_size"),({"status":b"429"},"unavailable"),
            ({"status":b"503"},"unavailable"),({"status":b"302"},"http_error"),
            ({"status":b"403"},"http_error"),({"body":b"x"*(RESPONSE_LIMIT+1)},"response_size")]:
            with self.subTest(reason=reason,kwargs=list(kwargs)):
                f = CurlFixture(p, **kwargs)
                with self.assertRaisesRegex(ValidationError, reason):
                    _curl_once(p, self.key, run=f)
                self.assertEqual(len(f.calls), 1)

    def test_modified_payload_endpoint_and_academic_scope_blocked(self):
        p = self.ps[0]
        f = CurlFixture(p)
        for changed in (replace(p,body=p.body+b" "),
                        replace(p,scope="fixture_alignment"),
                        replace(p,validator=replace(p.validator,provider=replace(p.validator.provider,endpoint="https://invalid.example")))):
            with self.assertRaisesRegex(ValidationError,"transport_synthetic_only"):
                _curl_once(changed,self.key,run=f)
        self.assertEqual(f.calls,[])

    def test_shared_provider_minute_budget_and_replay(self):
        # Plan aggregation and durable replay protection use the real
        # production planner/ledger, not a second in-memory rate limiter.
        a,b = self.ps[1:]
        provider = a.validator.provider.id
        self.assertEqual(provider,b.validator.provider.id)
        with self.assertRaisesRegex(ValidationError,"provider_budget"):
            self.plan([a,b],{provider:{"requests":1,"tokens":10000}})
        plan = self.plan([a,b])
        ledger = AttemptLedger(Path(self.tmp.name)/"replay.sqlite3",plan,initialize=True)
        ledger.reserve(a)
        with self.assertRaisesRegex(ValidationError,"attempt_already_reserved"):
            ledger.reserve(a)
        ledger.reserve(b)
        self.assertEqual(sum(r["status"]=="reserved" for r in ledger.snapshot()),2)

    def test_single_request_exceeds_minute_cap(self):
        # Isolate the actual executor's resource-policy check from the
        # frozen source-body validation (tested by reconstruction).
        p = self.ps[0]
        plan = self.plan([p])
        policy = replace(EXPERIMENT.profile.policy, max_requests=1,
            reserved_tokens=10000, minute_tokens=8000)
        fixture = SimpleNamespace(profile=SimpleNamespace(policy=policy,
            scope=EXPERIMENT.profile.scope), validators=EXPERIMENT.validators,
            reservations=lambda prepared:{p.identity["request_sha256"]:10000})
        with self.assertRaisesRegex(ValidationError,"academic_transport_budget"):
            verify_plan(plan,[p],experiment=fixture)


class SafeHttpDiagnosticTests(unittest.TestCase):
    def test_numeric_status_only_no_error_body(self):
        p=fixture_requests()[0]
        for status,reason in ((400,"http_error"),(401,"http_error"),
                (403,"http_error"),(404,"http_error"),(429,"unavailable"),
                (503,"unavailable"),(302,"http_error")):
            fixture=CurlFixture(p,status=str(status).encode(),body=b"private error text")
            with self.assertRaises(TransportHTTPError) as caught:
                _bounded_post(p,"fixture-only",run=fixture,approved_validator=p.validator, transport=RUNTIME.transport, policy=EXPERIMENT.profile.policy)
            self.assertEqual(str(caught.exception),reason)
            self.assertEqual(caught.exception.http_status,status)
            self.assertNotIn("private error text",repr(caught.exception))
            self.assertEqual(len(fixture.calls),1)
    def test_invalid_status_rejected(self):
        for status in (200,0,600,True,"400"):
            with self.assertRaisesRegex(ValidationError,"transport_http_status"):
                TransportHTTPError(status)
