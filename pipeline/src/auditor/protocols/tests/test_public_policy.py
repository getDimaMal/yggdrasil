"""Public-data routing is explicit, bounded and offline."""
import copy
import json
import unittest
from unittest.mock import patch
from auditor.protocols.wa_va_multi_agent_v1 import frozen_tasks, prepare_review, prepare
from auditor.models.contracts import ValidationError

class PublicTrainingPolicyTests(unittest.TestCase):
    def setUp(self):
        self.tasks=frozen_tasks()
        self.tid=self.tasks[0]["task_id"]
        # The source manifest is real; text rendering is mocked here.
        self.render=patch("auditor.protocols.wa_va_multi_agent_v1.render_payload",
            return_value=({"fixture":True},("A","B"),("A","B")))
        self.render.start()
        self.addCleanup(self.render.stop)

    def test_explicit_opt_in_changes_only_routing(self):
        for name in ("openrouter_nemotron","openrouter_muse"):
            a=prepare_review(name,self.tid,{})
            b=prepare_review(name,self.tid,{},public_training=True)
            x,y=json.loads(a.body),json.loads(b.body)
            self.assertEqual(x["provider"]["data_collection"],"deny")
            self.assertIs(x["provider"]["zdr"],True)
            self.assertEqual(y["provider"]["data_collection"],"allow")
            self.assertNotIn("zdr",y["provider"])
            self.assertFalse(y["provider"]["allow_fallbacks"])
            self.assertTrue(y["provider"]["require_parameters"])
            self.assertEqual(y["provider"]["max_price"],{"prompt":0,"completion":0,"request":0})
            self.assertEqual({k:v for k,v in x.items() if k!="provider"},
                             {k:v for k,v in y.items() if k!="provider"})
            self.assertEqual(a.payload_sha256,b.payload_sha256)
            self.assertNotEqual(a.identity["request_sha256"],b.identity["request_sha256"])

    def test_opt_in_rejects_nonpilot_and_wrong_provider(self):
        with self.assertRaisesRegex(ValidationError,"task_outside_pilot"):
            prepare_review("openrouter_muse","other",{},public_training=True)
        with self.assertRaisesRegex(ValidationError,"public_training_provider"):
            prepare_review("groq",self.tid,{},public_training=True)
        with self.assertRaisesRegex(ValidationError,"public_training_policy"):
            prepare_review("openrouter_muse",self.tid,{},public_training="yes")

    def test_every_descriptor_requires_rights(self):
        for key,value in (("license","unknown"),("attribution",""),("source_version","other")):
            tasks=copy.deepcopy(self.tasks)
            tasks[0]["washington"]["ancestors_by_distance"][0][0][key]=value
            with patch("auditor.protocols.wa_va_multi_agent_v1.frozen_tasks",return_value=tasks):
                with self.assertRaisesRegex(ValidationError,"public_training_source_rights"):
                    prepare_review("openrouter_muse",self.tid,{},public_training=True)


class AcademicRoutingPrivacyTests(unittest.TestCase):
    def test_academic_routing_privacy(self):
        for name in ("openrouter_nemotron","openrouter_muse"):
            p = prepare(name,"fixture",{"fixture":True},("A","B"),("A","B"),"frozen_wa_va")
            r = json.loads(p.body)["provider"]
            self.assertEqual(r["data_collection"],"deny")
            self.assertIs(r["zdr"],True)
            self.assertIs(r["allow_fallbacks"],False)
            self.assertEqual(r["max_price"],{"prompt":0,"completion":0,"request":0})
