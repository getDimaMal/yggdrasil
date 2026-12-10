import json
import unittest
from datetime import datetime, timedelta, timezone
from auditor.protocols.wa_va_multi_agent_v1 import pilot_validators, legacy_validators, baseline, compare, normalize, prepare_synthetic
from auditor.models.integrity import encode
from auditor.models.contracts import ValidationError
from auditor.services.planning import validate_identity
from auditor.services.planning import make_plan
from auditor.tests.support.transport import _curl_once, TransportSession
from auditor.tests.support.responses import envelope
from auditor.tests.support.transport import CurlFixture

class GroqPilotTests(unittest.TestCase):
    def test_new_cohort(self):
        ps=[prepare_synthetic(n) for n in pilot_validators()]
        self.assertEqual([p.validator.model.name for p in ps],["openai/gpt-oss-120b","qwen/qwen3.8-27b","openai/gpt-oss-20b"])
        self.assertEqual(len({p.identity["request_sha256"] for p in ps}),3)
        self.assertEqual(len({p.payload_sha256 for p in ps}),1)
        self.assertEqual(ps[0].validator,legacy_validators()["groq"])
        for p in ps:
            b=json.loads(p.body)
            self.assertEqual(b["response_format"],baseline()[0]["response_format"])
            self.assertEqual(b["messages"],json.loads(ps[0].body)["messages"])
            self.assertEqual(b["reasoning_effort"],"low")
            self.assertEqual(b["max_completion_tokens"],1200)
            self.assertEqual(p.validator.provider.key_name,"GROQ_API_KEY")
            validate_identity(p.identity)
            self.assertEqual(_curl_once(p,"fixture-only",run=CurlFixture(p)),encode(envelope(p)))
        r=compare(ps,[normalize(p,encode(envelope(p))) for p in ps])
        self.assertTrue(r["relation_agreement"])
        self.assertIsNone(r["accepted_relation"])
        with self.assertRaisesRegex(ValidationError,"validator_set"):
            compare([*ps[:2],prepare_synthetic("openrouter_muse")],[])

    def test_shared_provider_budget(self):
        p,q=[prepare_synthetic(n) for n in ("groq_qwen","groq_oss20")]
        f=CurlFixture(p)
        plan=make_plan(activation_id="groq-pilot-fixture",approval_ref="fixture",
            rights_ref="fixture",revision="a"*64,
            expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
            prepared=[p,q],reservations={v.identity["request_sha256"]:6000 for v in (p,q)},
            provider_budgets={"groq":{"requests":2,"tokens":12000}})
        session=TransportSession(plan,[p,q],minute_limits={"groq":{"requests":30,"tokens":8000}},
                                 run=f,clock=lambda:0)
        session.send(p,"fixture-only")
        with self.assertRaisesRegex(ValidationError,"transport_minute_budget"):
            session.send(q,"fixture-only")
        self.assertEqual(len(f.calls),1)
