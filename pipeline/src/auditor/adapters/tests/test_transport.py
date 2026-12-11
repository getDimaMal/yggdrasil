from dataclasses import replace
from datetime import datetime,timedelta,timezone
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest

from auditor.tests.support.experiment import pilot_validators, prepare_synthetic
from auditor.models.contracts import ValidationError, RESPONSE_LIMIT, PreparedRequest
from auditor.models.integrity import encode
from auditor.tests.support.experiment import make_plan
from auditor.adapters.transport import _bounded_post, TransportHTTPError
from auditor.tests.support.transport import TransportSession, _curl_once, CurlFixture
from auditor.tests.support.responses import envelope
from auditor.tests.support.catalog import reviewed_catalog
from auditor.adapters.catalog import load_active_catalog, configured_validator
from auditor.models.integrity import digest

def fixture_requests():
    catalog = load_active_catalog()
    result = []
    for model_id in catalog[1]:
        validator = configured_validator(validator_id="validator-" + model_id,
            model_id=model_id, protocol_id="fixture-protocol", max_output=500,
            catalog=catalog)
        body = encode({"model": validator.model.name, "fixture": True})
        result.append(PreparedRequest(validator, "fixture-task", "synthetic", "", "",
            digest(b"fixture-protocol"), digest(b"fixture-payload"), ("A", "B"),
            ("A", "B"), body))
    return result


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(reviewed_catalog())
        self.ps = fixture_requests()
        self.key = "fixture-not-a-real-key"

    def post(self, prepared, key, *, run):
        return _bounded_post(prepared, key, run=run, approved_validator=prepared.validator)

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
            for flag in ("--no-location","--noproxy","--max-filesize","--max-time","--retry"):
                self.assertIn(flag,args)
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
            _bounded_post(changed, self.key, run=f, approved_validator=p.validator)
        for field, value in (("endpoint", "https://invalid.example"),
                             ("key_name", "OTHER_API_KEY")):
            v = replace(p.validator, provider=replace(p.validator.provider, **{field:value}))
            with self.assertRaisesRegex(ValidationError, "transport_provider"):
                _bounded_post(replace(p, validator=v), self.key, run=f, approved_validator=v)
        self.assertEqual(f.calls, [])


class HistoricalTransportSessionTests(unittest.TestCase):
    def setUp(self):
        self.ps=[prepare_synthetic(n) for n in pilot_validators()]
        self.key="fixture-not-a-real-key"
    def session(self,ps,run,limits=None,clock=lambda:0):
        caps={}
        for p in ps:
            c=caps.setdefault(p.validator.provider.id,{"requests":0,"tokens":0})
            c["requests"]+=1
            c["tokens"]+=10000
        plan=make_plan(activation_id="transport-fixture",approval_ref="fixture",
            rights_ref="fixture",revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=ps,reservations={p.identity["request_sha256"]:10000 for p in ps},
            provider_budgets=caps)
        return TransportSession(plan,ps,minute_limits=caps if limits is None else limits,
                                run=run,clock=clock)
    def test_unknown_outcomes_never_retry(self):
        p=self.ps[0]
        for kwargs,reason in [({"timeout":True},"transport_unknown_outcome"),
            ({"returncode":28},"transport_unknown_outcome"),
            ({"returncode":63},"response_size"),({"status":b"429"},"unavailable"),
            ({"status":b"503"},"unavailable"),({"status":b"302"},"http_error"),
            ({"status":b"403"},"http_error"),({"body":b"x"*(RESPONSE_LIMIT+1)},"response_size")]:
            f=CurlFixture(p,**kwargs)
            s=self.session([p],f)
            with self.assertRaisesRegex(ValidationError,reason):
                s.send(p,self.key)
            with self.assertRaisesRegex(ValidationError,"transport_stopped"):
                s.send(p,self.key)
            self.assertEqual(len(f.calls),1)
    def test_modified_payload_endpoint_and_academic_scope_blocked(self):
        p=self.ps[0]
        f=CurlFixture(p)
        for changed in (replace(p,body=p.body+b" "),
                        replace(p,scope="frozen_wa_va"),
                        replace(p,validator=replace(p.validator,provider=replace(p.validator.provider,endpoint="https://invalid.example")))):
            with self.assertRaisesRegex(ValidationError,"transport_synthetic_only"):
                _curl_once(changed,self.key,run=f)
        self.assertEqual(f.calls,[])
    def test_shared_provider_minute_budget_and_replay(self):
        a,b=self.ps[1:]
        f=CurlFixture(a)
        now=[0]
        s=self.session([a,b],f,{a.validator.provider.id:{"requests":1,"tokens":10000}},lambda:now[0])
        s.send(a,self.key)
        with self.assertRaisesRegex(ValidationError,"attempt_already_reserved"):
            s.send(a,self.key)
        with self.assertRaisesRegex(ValidationError,"transport_minute_budget"):
            s.send(b,self.key)
        self.assertEqual(len(f.calls),1)
        now[0]=61
        s.send(b,self.key)
        self.assertEqual(len(f.calls),2)
    def test_single_request_exceeds_minute_cap(self):
        p=self.ps[0]
        f=CurlFixture(p)
        s=self.session([p],f,{p.validator.provider.id:{"requests":30,"tokens":8000}})
        with self.assertRaisesRegex(ValidationError,"transport_minute_budget"):
            s.send(p,self.key)
        self.assertEqual(f.calls,[])


class SafeHttpDiagnosticTests(unittest.TestCase):
    def test_numeric_status_only_no_error_body(self):
        self.enterContext(reviewed_catalog())
        p=fixture_requests()[0]
        for status,reason in ((400,"http_error"),(401,"http_error"),
                (403,"http_error"),(404,"http_error"),(429,"unavailable"),
                (503,"unavailable"),(302,"http_error")):
            fixture=CurlFixture(p,status=str(status).encode(),body=b"private error text")
            with self.assertRaises(TransportHTTPError) as caught:
                _bounded_post(p,"fixture-only",run=fixture,approved_validator=p.validator)
            self.assertEqual(str(caught.exception),reason)
            self.assertEqual(caught.exception.http_status,status)
            self.assertNotIn("private error text",repr(caught.exception))
            self.assertEqual(len(fixture.calls),1)
    def test_invalid_status_rejected(self):
        for status in (200,0,600,True,"400"):
            with self.assertRaisesRegex(ValidationError,"transport_http_status"):
                TransportHTTPError(status)
