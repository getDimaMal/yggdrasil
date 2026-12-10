import unittest

from auditor.models.contracts import ValidationError
from auditor.protocols.wa_va_multi_agent_v1 import prepare_synthetic
from auditor.adapters.transport import TransportHTTPError
from auditor.tests.support.transport import _curl_once
from auditor.tests.test_transport import CurlFixture

class SafeHttpDiagnosticTests(unittest.TestCase):
    def test_numeric_status_only_no_error_body(self):
        p=prepare_synthetic("openrouter_nemotron")
        for status,reason in ((400,"http_error"),(401,"http_error"),
                (403,"http_error"),(404,"http_error"),(429,"unavailable"),
                (503,"unavailable"),(302,"http_error")):
            fixture=CurlFixture(p,status=str(status).encode(),body=b"private error text")
            with self.assertRaises(TransportHTTPError) as caught:
                _curl_once(p,"fixture-only",run=fixture)
            self.assertEqual(str(caught.exception),reason)
            self.assertEqual(caught.exception.http_status,status)
            self.assertNotIn("private error text",repr(caught.exception))
            self.assertEqual(len(fixture.calls),1)
    def test_invalid_status_rejected(self):
        for status in (200,0,600,True,"400"):
            with self.assertRaisesRegex(ValidationError,"transport_http_status"):
                TransportHTTPError(status)
