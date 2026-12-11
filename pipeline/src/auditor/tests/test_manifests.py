"""Manifest catalogs and external trust anchors are distinct."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from auditor.models.integrity import digest

from auditor.models.integrity import ValidationError
from auditor.manifests import (_resolve_validators, load_profile,
    load_infrastructure)
from auditor.models.catalog import parse_catalog, resolve_validator
from auditor.models.context import ExecutionTrust
from auditor.services.authorization import require_reviewed_profile
from auditor.tests.fixtures import (PROFILE, PROFILE_ROOT, PROFILE_PATH, PROFILE_BLOB,
    profile_checkout, pilot_validators, PROTOCOL, prepare_synthetic,
    receipt_contexts, validate_plan, pilot_store,
    PROVIDERS, MODELS, DEPLOYMENT, STORAGE, IDENTITY, RUNTIME, AcademicLiveFixture)
from auditor.tests.fixtures import EXPERIMENT


class CatalogTests(unittest.TestCase):
    def test_manifest_catalog_resolves_models_without_deployment_catalog(self):
        before = receipt_contexts()
        providers, models = parse_catalog(PROVIDERS, MODELS)
        new = dict(MODELS, added={"provider_id": "provider-a", "model_name": "fixture/added"})
        p, m = parse_catalog(PROVIDERS, new)
        validator = resolve_validator(p, m, validator_id="added", model_id="added",
                                      protocol_id="fixture", max_output_tokens=500, reasoning_effort="low")
        self.assertEqual(validator.model.name, "fixture/added")
        self.assertEqual(validator.provider, providers["provider-a"])
        self.assertNotIn("added", models)
        self.assertEqual(receipt_contexts(), before)
        with self.assertRaises(TypeError):
            models["added"] = validator.model

    def test_reasoning_effort_is_explicit_and_wire_specific(self):
        from auditor.models.wire import build_request
        providers, models = parse_catalog(PROVIDERS, MODELS)
        def resolve(model_id, effort):
            return resolve_validator(providers, models, validator_id="v",
                model_id=model_id, protocol_id=PROTOCOL, max_output_tokens=500,
                reasoning_effort=effort)
        for effort in ("low", "medium", "high"):
            validator = resolve("model-a", effort)
            body = json.loads(build_request(validator, "fixture", {}, {}))
            self.assertEqual(body["reasoning_effort"], effort)
        for model, effort in (("model-a", None), ("model-a", True),
                              ("model-a", []), ("model-a", "unknown"), ("model-b", "low")):
            with self.subTest(model=model, effort=effort), self.assertRaisesRegex(
                    ValidationError, "config_reasoning_effort"):
                resolve(model, effort)
        body = json.loads(build_request(resolve("model-b", None), "fixture", {}, {}))
        self.assertNotIn("reasoning_effort", body)

    def test_provider_structure_and_wire_protocol(self):
        for key, value in (("endpoint", "http://invalid.example"),
                           ("endpoint", "https://user@invalid.example"),
                           ("credential_ref", "bad name"), ("wire_protocol", "unknown")):
            with self.subTest(key=key), self.assertRaisesRegex(ValidationError, "config_provider"):
                parse_catalog(dict(PROVIDERS, **{"provider-a": dict(PROVIDERS["provider-a"], **{key:value})}), MODELS)

    def test_models_and_validators_reject_invalid_contracts(self):
        for new in ({"provider_id": "unknown", "model_name": "fixture/new"},
                    MODELS["model-a"]):
            with self.assertRaises(ValidationError):
                parse_catalog(PROVIDERS, dict(MODELS, added=new))
        providers, models = parse_catalog(PROVIDERS, MODELS)
        for cap in (0, -1, True, 32769):
            with self.assertRaises(ValidationError):
                resolve_validator(providers, models, validator_id="v", model_id="model-a",
                                  protocol_id=PROTOCOL, max_output_tokens=cap, reasoning_effort="low")


class DeploymentTrustTests(unittest.TestCase):
    def test_profile_and_secret_reference_require_external_review(self):
        experiment = EXPERIMENT
        require_reviewed_profile(experiment, DEPLOYMENT)
        for changes, error in (({"profile_blob": "0"*64}, "execution_profile_pin"),
                               ({"credential_ref": "OTHER_API_KEY"}, "execution_credential_binding")):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValidationError, error):
                require_reviewed_profile(experiment, replace(DEPLOYMENT, **changes))
        with self.assertRaisesRegex(ValidationError, "deployment_trust"):
            require_reviewed_profile(experiment, None)
        with self.assertRaisesRegex(ValidationError, "deployment_trust"):
            ExecutionTrust(Path("relative"), "a"*64, "b"*64, "SECRET")

    def test_resolved_profile_cannot_change_while_retaining_old_pin(self):
        from types import SimpleNamespace
        p = EXPERIMENT.profile
        v = p.validators[0]
        mutations = (
            ({"policy": replace(p.policy, spacing_seconds=p.policy.spacing_seconds+1)}, "execution_profile_binding"),
            ({"source_url": "https://example.invalid/changed"}, "execution_profile_binding"),
            ({"validators": (replace(v, provider=replace(v.provider,
                endpoint="https://example.invalid/changed")), *p.validators[1:])}, "execution_profile_binding"),
            ({"manifest_bytes": p.manifest_bytes+b" "}, "execution_profile_pin"),
            ({"source_rights_bytes": p.source_rights_bytes+b" "}, "profile_rights_digest"),
            ({"selected_tasks_bytes": b"[]"}, "execution_profile_binding"),
        )
        for changes, error in mutations:
            with self.subTest(changes=changes), self.assertRaisesRegex(ValidationError, error):
                require_reviewed_profile(SimpleNamespace(profile=replace(p, **changes)), DEPLOYMENT)

    def test_infrastructure_pin_is_independent(self):
        self.assertEqual(load_infrastructure(DEPLOYMENT), (IDENTITY, STORAGE, RUNTIME))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "infrastructure.json"
            path.write_bytes(DEPLOYMENT.infrastructure_path.read_bytes() + b" ")
            with self.assertRaisesRegex(ValidationError, "infrastructure_digest"):
                load_infrastructure(replace(DEPLOYMENT, infrastructure_path=path))

    def test_infrastructure_binds_profile_and_distinct_journal(self):
        doc = json.loads(DEPLOYMENT.infrastructure_path.read_bytes())
        for changes, error in (
                ({"profile_blob": "0"*64}, "infrastructure_profile"),
                ({"version": True}, "infrastructure_schema"),
                ({"version": 1}, "infrastructure_schema"),
                ({"version": 3}, "infrastructure_schema"),
                ({"storage": doc["journal"]}, "infrastructure_schema"),
                ({"runtime": {}}, "infrastructure_schema"),
                ({"runtime": dict(doc["runtime"], checkout_git_timeout_seconds=31)}, "runtime_git_timeout"),
                ({"runtime": dict(doc["runtime"], checkout_git_timeout_seconds=True)}, "runtime_git_timeout"),
                ({"journal": dict(doc["journal"], git_timeout_seconds=46)}, "store_git_timeout"),
                ({"journal": dict(doc["journal"], git_timeout_seconds=0)}, "store_git_timeout"),
                ({"runtime": dict(doc["runtime"], transport={"connect_timeout_seconds": 11, "request_timeout_seconds": 60})}, "runtime_transport_policy"),
                ({"runtime": dict(doc["runtime"], transport={"connect_timeout_seconds": 5, "request_timeout_seconds": 4})}, "runtime_transport_policy"),
                ({"runtime": dict(doc["runtime"], transport={"connect_timeout_seconds": 5, "request_timeout_seconds": 61})}, "runtime_transport_policy"),
                ({"runtime": dict(doc["runtime"], claim_wait_seconds=151, claim_poll_seconds=3)}, "runtime_claim_policy"),
                ({"runtime": dict(doc["runtime"], claim_wait_seconds=5, claim_poll_seconds=6)}, "runtime_claim_policy"),
                ({"runtime": dict(doc["runtime"], claim_wait_seconds=True, claim_poll_seconds=1)}, "runtime_claim_policy"),
                ({"runtime": dict(doc["runtime"], claim_wait_seconds=5, claim_poll_seconds=0)}, "runtime_claim_policy"),
                ({"journal": dict(doc["journal"], ref=IDENTITY.ref)}, "infrastructure_journal_ref"),
                ({"journal": dict(doc["journal"], remote="https://github.com/other/repo.git")},
                 "execution_storage_repository"),
                ({"journal": dict(doc["journal"], profile_blob=DEPLOYMENT.profile_blob)},
                 "infrastructure_schema")):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as d:
                path = Path(d) / "infrastructure.json"
                raw = json.dumps(dict(doc, **changes)).encode()
                path.write_bytes(raw)
                with self.assertRaisesRegex(ValidationError, error):
                    load_infrastructure(replace(DEPLOYMENT, infrastructure_path=path,
                                                        infrastructure_sha256=digest(raw)))


class ManifestValidatorTests(unittest.TestCase):
    def test_profile_size_limits_cannot_exceed_safety_ceilings(self):
        for field, invalid in (("max_request_bytes", 6001),
                               ("max_response_bytes", 1000001),
                               ("max_result_bytes", 100001),
                               ("max_request_bytes", True),
                               ("max_response_bytes", 0)):
            with self.subTest(field=field, invalid=invalid):
                with self.assertRaisesRegex(ValidationError, "profile_size_limits"):
                    replace(EXPERIMENT.profile.policy, **{field: invalid})

    def test_profile_digest_and_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            path = root / PROFILE_PATH
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            with self.assertRaisesRegex(ValidationError, "profile_digest"):
                load_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB,
                                        repository_root=root)
            raw = b'{"schema":"experiment-profile","schema":"experiment-profile"}'
            path.write_bytes(raw)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.assertRaisesRegex(ValidationError, "config_duplicate_key"):
                load_profile(PROFILE_PATH, expected_blob=pin, repository_root=root)

    def test_manifest_has_one_explicit_ordered_validator_set(self):
        def load(doc):
            return _resolve_validators(doc, PROTOCOL, "fixture-provider")

        self.assertEqual(load(PROFILE), EXPERIMENT.profile.validators)
        rows = PROFILE["validators"]
        self.assertEqual(load(dict(PROFILE, validators=list(reversed(rows)))),
                         tuple(reversed(EXPERIMENT.profile.validators)))
        for invalid in ([], rows + [rows[0]], rows[:-1],
                        [dict(rows[0], id="other"), *rows],
                        [dict(rows[0], cohort="other"), *rows[1:]]):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(
                    ValidationError, "profile_validator_binding"):
                load(dict(PROFILE, validators=invalid))

    def test_receipts_depend_only_on_frozen_inputs(self):
        before = receipt_contexts()
        manifest = validate_plan()
        fixture = AcademicLiveFixture()
        bundle = fixture.observed()
        expected = pilot_store()._validate_result(bundle, fixture.batch, fixture.head)
        self.assertEqual(EXPERIMENT.receipt_contexts(), before)
        self.assertEqual(validate_plan(), manifest)
        self.assertEqual(pilot_store()._validate_result(bundle, fixture.batch, fixture.head), expected)
