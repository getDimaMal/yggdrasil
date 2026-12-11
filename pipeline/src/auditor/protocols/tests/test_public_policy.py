"""An explicitly selected experiment cannot opt into an unreviewed public-training route."""
import copy
import json
import unittest
from unittest.mock import patch

from auditor.tests.fixtures import frozen_tasks, prepare_review, prepare_synthetic, pilot_validators
from auditor.models.contracts import ValidationError
from auditor.models.wire import public_training_body
from auditor.tests.fixtures import provider_wire_fixture

class PublicTrainingPolicyTests(unittest.TestCase):
    def setUp(self):
        self.tasks=frozen_tasks()
        self.tid=self.tasks[0]["task_id"]
        self.render=patch("auditor.protocols.academic_alignment.render_payload",
            return_value=({"fixture":True},("A","B"),("A","B")))
        self.render_mock=self.render.start()
        self.addCleanup(self.render.stop)

    def test_explicit_opt_in_is_rejected(self):
        for name in pilot_validators():
            p=prepare_review(name,self.tid,{})
            self.assertNotIn("provider",json.loads(p.body))
            with self.assertRaisesRegex(ValidationError,"public_training_provider"):
                prepare_review(name,self.tid,{},public_training=True)

    def test_opt_in_rejects_outside_experiment_and_invalid_policy(self):
        with self.assertRaisesRegex(ValidationError,"task_outside_experiment"):
            prepare_review("validator-a","other",{},public_training=True)
        with self.assertRaisesRegex(ValidationError,"public_training_policy"):
            prepare_review("validator-a",self.tid,{},public_training="yes")
        with self.assertRaisesRegex(ValidationError,"unsupported_configuration"):
            prepare_review("unknown-model",self.tid,{})

    def test_source_rights_do_not_grant_public_training(self):
        for key,value in (("license","unknown"),("attribution",""),("source_version","other")):
            tasks=copy.deepcopy(self.tasks)
            tasks[0]["washington"]["node"][key]=value
            with patch("auditor.services.experiment.Experiment.frozen_tasks",return_value=tasks):
                with self.assertRaisesRegex(ValidationError,"public_training_provider"):
                    prepare_review("validator-a",self.tid,{},public_training=True)
        self.render_mock.assert_not_called()


class AcademicRoutingPrivacyTests(unittest.TestCase):
    def test_academic_routing_privacy(self):
        # A fabricated wire-only provider fixture is not a scientific validator.
        p=provider_wire_fixture(prepare_synthetic("validator-a"))
        r=json.loads(p.body)["provider"]
        self.assertEqual(r["data_collection"],"deny")
        self.assertIs(r["zdr"],True)
        self.assertIs(r["allow_fallbacks"],False)
        self.assertEqual(r["max_price"],{"prompt":0,"completion":0,"request":0})
        public=json.loads(public_training_body(p))
        self.assertEqual(public["provider"]["data_collection"],"allow")
        self.assertNotIn("zdr",public["provider"])
        self.assertEqual({k:v for k,v in json.loads(p.body).items() if k!="provider"},
                         {k:v for k,v in public.items() if k!="provider"})
        with self.assertRaisesRegex(ValidationError,"unsupported_configuration"):
            prepare_synthetic(p.validator.id)


    def test_wire_contract_is_independent_of_provider_identifier(self):
        from dataclasses import replace
        from auditor.models.wire import build_request, normalize, receipt_usage_counts
        from auditor.tests.fixtures import envelope
        from auditor.models.integrity import encode

        for p in (prepare_synthetic("validator-a"), provider_wire_fixture(prepare_synthetic("validator-a"))):
            original = json.loads(p.body)
            provider = replace(p.validator.provider, id="independent-provider")
            validator = replace(p.validator, provider=provider,
                                model=replace(p.validator.model, provider_id=provider.id))
            rebuilt = build_request(validator, original["messages"][0]["content"],
                original["response_format"], json.loads(original["messages"][1]["content"]),
                strict_privacy=True)
            self.assertEqual(rebuilt, p.body)
            request = replace(p, validator=validator, body=rebuilt)
            response = envelope(request)
            result = normalize(request, encode(response), validate_decision=lambda _, value: value)
            self.assertEqual(receipt_usage_counts(request, result["usage"]),
                {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30})
            if "cost" in response["usage"]:
                for cost in (None, True, 0.1):
                    response["usage"]["cost"] = cost
                    with self.assertRaisesRegex(ValidationError, "zero_cost_not_confirmed"):
                        normalize(request, encode(response), validate_decision=lambda _, value: value)
            bad = replace(validator, provider=replace(provider, wire_protocol="unknown"),
                          reasoning_effort=None)
            with self.assertRaisesRegex(ValidationError, "request_provider_contract"):
                build_request(bad, "", {}, {})
