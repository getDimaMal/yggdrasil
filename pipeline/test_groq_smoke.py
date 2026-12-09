import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from groq_smoke import fixtures, run
from llm_providers import GroqProvider, ProviderError, GROQ_MODEL, GROQ_URL


class FakeProvider(GroqProvider):
    def __init__(self, fail=False):
        self.calls=0
        self.fail=fail
    def complete(self, body, key):
        self.calls+=1
        if self.fail:
            raise ProviderError("quota_pause_429")
        payload=json.loads(body["messages"][1]["content"])
        ids=[s["requirement"]["id"] for s in payload.values()]
        relation="equivalent" if "equivalent" in ids[0] else "unrelated"
        return {"relation":relation,"grade_comparison":"same_or_overlapping",
                "rationale":"Synthetic test judgment.","wa_components":["test"],
                "va_components":["test"],"evidence_ids":ids}, {
                "input_tokens":500,"output_tokens":200,"model":GROQ_MODEL}


class GroqTests(unittest.TestCase):
    def test_schema(self):
        _,payload,_=next(fixtures())
        body=GroqProvider().prepare(payload)
        self.assertEqual(body["model"],GROQ_MODEL)
        self.assertTrue(body["response_format"]["json_schema"]["strict"])
        self.assertNotIn("tools",body)
        self.assertNotIn("service_tier",body)
    def test_default_no_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider=FakeProvider()
            summary=run(Path(tmp),provider=provider)
            self.assertEqual(provider.calls,0)
            self.assertEqual(summary["attempted"],0)
            self.assertFalse((Path(tmp)/"decisions.json").exists())
    def test_mock_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider=FakeProvider()
            summary=run(Path(tmp),True,"fake",provider)
            self.assertEqual(summary["validated"],2)
            self.assertEqual(summary["expected_relation_matches"],2)
            self.assertEqual(summary["accepted_labels"],0)
    def test_quota_stops_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider=FakeProvider(True)
            with self.assertRaisesRegex(ProviderError,"quota_pause_429"):
                run(Path(tmp),True,"fake",provider)
            self.assertEqual(provider.calls,1)
            summary=json.loads((Path(tmp)/"summary.json").read_text())
            self.assertEqual(summary["validated"],0)
            self.assertEqual(summary["status"],"quota_pause_429")
    def test_transport_429_no_retry(self):
        _,payload,_=next(fixtures())
        provider=GroqProvider()
        error=urllib.error.HTTPError(GROQ_URL,429,"rate limit",{},io.BytesIO(b"private"))
        with patch("llm_providers.urllib.request.build_opener") as builder:
            opener=builder.return_value
            opener.open.side_effect=error
            with self.assertRaisesRegex(ProviderError,"quota_pause_429"):
                provider.complete(provider.prepare(payload),"fake")
            self.assertEqual(opener.open.call_count,1)
    def test_missing_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider=FakeProvider()
            with self.assertRaisesRegex(ProviderError,"missing_key"):
                run(Path(tmp),True,"",provider)
            self.assertEqual(provider.calls,0)


if __name__=="__main__":
    unittest.main()
