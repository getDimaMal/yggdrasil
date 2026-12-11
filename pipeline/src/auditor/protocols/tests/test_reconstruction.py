import copy
import json
import tempfile
import unittest
from unittest.mock import patch

from auditor.tests.fixtures import validate_plan, verify_reconstruction, RESERVED_TOKENS
from auditor.tests.fixtures import (receipt_contexts, profile_checkout,
    PROFILE, PROFILE_PATH, PROFILE_BLOB)
from auditor.manifests import load_profile
from auditor.models.integrity import digest
from auditor.models.integrity import ValidationError
from auditor.tests.fixtures import EXPERIMENT, PROFILE_ROOT, FIXTURE

class AcademicPlanTests(unittest.TestCase):
    def test_pinned_manifest(self):
        report = validate_plan()
        self.assertEqual(len(report["requests"]), 12)
        self.assertEqual(sum(r["reserved_tokens"] for r in report["requests"]), RESERVED_TOKENS)
        self.assertEqual(verify_reconstruction(report), report)
        self.assertFalse(report["execution_authorized"])

    def test_modified_preparation_rejected_by_profile_pin(self):
        with tempfile.TemporaryDirectory() as directory:
            root = profile_checkout(directory)
            path = root / PROFILE_PATH
            doc = json.loads(path.read_bytes())
            doc["preparation"]["requests"][0]["reserved_tokens"] += 1
            path.write_text(json.dumps(doc))
            with self.assertRaisesRegex(ValidationError, "profile_digest"):
                load_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB, repository_root=root)

    def test_changed_reconstruction_rejected(self):
        for field in ("request_sha256", "reserved_tokens", "payload_sha256"):
            report = copy.deepcopy(validate_plan())
            report["requests"][0][field] = "changed"
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValidationError, "academic_reconstruction_mismatch"):
                    verify_reconstruction(report)


class AcademicReceiptTests(unittest.TestCase):
    def test_exact_frozen_metadata(self):
        views,attempts=receipt_contexts()
        self.assertEqual(len(views),12)
        self.assertEqual(sum(a["reserved_tokens"] for a in attempts),RESERVED_TOKENS)
        for a in attempts:
            p=views[a["identity"]["request_sha256"]]
            self.assertEqual(p.identity,a["identity"])
            self.assertTrue(set(p.primary_ids)<=set(p.evidence_ids))
            self.assertFalse(hasattr(p,"body"))


class ProfileIntegrityTests(unittest.TestCase):
    def test_missing_and_modified_profile_inputs_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            protocol = root / PROFILE["inputs"]["protocol"]["path"]
            original = protocol.read_bytes()
            protocol.unlink()
            with self.assertRaisesRegex(ValidationError, "baseline_protocol_digest"):
                load_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB, repository_root=root)
            protocol.write_bytes(original)
            rights = root / PROFILE["inputs"]["source_rights"]["path"]
            rights.write_bytes(rights.read_bytes() + b" ")
            with self.assertRaisesRegex(ValidationError, "profile_rights_digest"):
                load_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB, repository_root=root)

    def test_method_and_rights_cannot_supply_execution_configuration(self):
        for section, changes, error in (
                ("protocol", {"provider": "unreviewed"}, "scientific_protocol_schema"),
                ("protocol", {"protocol_id": "other-method"}, "scientific_protocol_schema"),
                ("protocol", {"version": True}, "scientific_protocol_schema"),
                ("source_rights", {"execution_authorized": True}, "source_rights_schema"),
                ("source_rights", {"activation": {}}, "source_rights_schema"),
                ("source_rights", {"arbitrary_provider": {}}, "source_rights_schema")):
            with self.subTest(section=section, changes=changes), tempfile.TemporaryDirectory() as d:
                root = profile_checkout(d)
                profile_path = root / PROFILE_PATH
                doc = json.loads(profile_path.read_bytes())
                ref = doc["inputs"][section]
                path = root / ref["path"]
                modified = dict(json.loads(path.read_bytes()), **changes)
                raw = json.dumps(modified).encode()
                path.write_bytes(raw)
                ref["git_blob_sha256"] = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
                profile_raw = json.dumps(doc).encode()
                profile_path.write_bytes(profile_raw)
                pin = digest(b"blob " + str(len(profile_raw)).encode() + b"\0" + profile_raw)
                with self.assertRaisesRegex(ValidationError, error):
                    load_profile(PROFILE_PATH, expected_blob=pin, repository_root=root)

    def test_profile_pin_is_independent_of_subordinate_hashes(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            path = root / PROFILE_PATH
            doc = json.loads(path.read_bytes())
            doc["execution_policy"]["spacing_seconds"] += 1
            path.write_text(json.dumps(doc))
            with self.assertRaisesRegex(ValidationError, "profile_digest"):
                load_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB, repository_root=root)

    def test_profile_schema_and_version_are_explicit(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            path = root / PROFILE_PATH
            doc = json.loads(path.read_bytes())
            self.assertEqual(doc["schema"], "experiment-profile")
            self.assertEqual(doc["version"], 3)
            for changes in ({"schema": "unknown"}, {"version": 1}, {"version": 2}, {"version": 4},
                            {"version": True}, {"version": "1"}):
                raw = json.dumps(dict(doc, **changes)).encode()
                path.write_bytes(raw)
                pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
                with self.subTest(changes=changes), self.assertRaisesRegex(
                        ValidationError, "profile_schema"):
                    load_profile(PROFILE_PATH, expected_blob=pin,
                                            repository_root=root)

    def test_explicit_profile_selection_and_safe_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            path = root / PROFILE_PATH
            profile = load_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB,
                                              repository_root=root)
            self.assertEqual(profile, EXPERIMENT.profile)
            doc = json.loads(path.read_bytes())
            doc["experiment_id"] = doc["preparation"]["experiment_id"] = "offline-fixture"
            raw = json.dumps(doc).encode()
            path.write_bytes(raw)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            other = load_profile(PROFILE_PATH, expected_blob=pin,
                                            repository_root=root)
            self.assertEqual(other.experiment_id, "offline-fixture")
            self.assertEqual(other.selected_tasks_bytes, profile.selected_tasks_bytes)
            doc["inputs"]["tasks"]["path"] = "data/../outside.json"
            raw = json.dumps(doc).encode()
            path.write_bytes(raw)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.assertRaisesRegex(ValidationError, "profile_path"):
                load_profile(PROFILE_PATH, expected_blob=pin,
                                        repository_root=root)

    def test_mismatched_profile_inputs_and_policy_are_rejected(self):
        from dataclasses import replace
        from auditor.services.experiment import Experiment
        experiment = EXPERIMENT
        p = experiment.profile
        cases = (
            (dict(protocol_id="wrong"), "profile_validator_binding"),
            (dict(source_sha256="0"*64), "experiment_preparation"),
            (dict(tasks_sha256="0"*64), "profile_task_digest"),
            (dict(validators=p.validators[:-1]), "profile_validator_binding"),
            (dict(preparation_bytes=p.preparation_bytes + b" "), "profile_evidence_digest"),
            (dict(policy=replace(p.policy, minute_tokens=1)), "academic_reservation"),
            (dict(source_version="other"), "profile_source_version"),
        )
        for changes, error in cases:
            with self.subTest(changes=list(changes)), self.assertRaisesRegex(ValidationError, error):
                Experiment(replace(p, **changes), experiment.method)

    def test_explicit_source_reader_uses_pinned_version_and_url(self):
        experiment = EXPERIMENT
        profile = experiment.profile
        def reader(consume, sha, *, url):
            self.assertEqual(sha, profile.source_sha256)
            self.assertEqual(url, profile.source_url)
            # Missing source descriptors must fail before any request is built.
        with patch("common.RELEASE", "unrelated-release"), self.assertRaisesRegex(ValidationError, "source_missing"):
            experiment.reconstruct(reader, lambda node, props, **kw: self.fail("unexpected record"))


class CurrentProfileTests(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        from auditor.tests.profile_fixture import ProfileFixture

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = ProfileFixture(self.root)
        self.entry = self.fixture.entry
        self.experiment = self.fixture.experiment
        self.profile = self.experiment.profile

    def test_profile_is_independent_of_completed_results(self):
        from pathlib import Path
        from shutil import copyfile
        from auditor import compose_experiment
        from auditor.protocols import academic_alignment
        from auditor.models.experiment import ExperimentProfile
        entry = self.entry
        doc = json.loads((self.root / entry["profile"]).read_bytes())
        self.assertIs(type(self.profile), ExperimentProfile)
        self.assertNotIn("evidence", doc)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for path in [entry["profile"], *(r["path"] for r in doc["inputs"].values())]:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                copyfile(self.root / path, target)
            self.assertEqual(compose_experiment(profile_path=entry["profile"],
                expected_blob=entry["git_blob_sha256"], repository_root=root,
                method=academic_alignment), self.experiment)

    def test_request_coverage_and_bounded_budget(self):
        from auditor.models.integrity import encode
        p = self.profile.policy
        report = self.experiment.validate_plan()
        views, attempts = self.experiment.receipt_contexts()
        task = self.fixture.tasks[0]
        rows = self.fixture.rows
        count = len(rows)
        self.assertEqual((len(views), len(attempts), p.max_requests), (count, count, count))
        self.assertEqual(sum(r["reserved_tokens"] for r in attempts), p.reserved_tokens)
        self.assertEqual(max(r["reserved_tokens"] for r in attempts),
                         max(r["reservation_floor"] for r in rows) + p.reservation_margin)
        self.assertEqual(p.paid_budget, 0)
        self.assertEqual(report["descriptor_count"], len(self.experiment.method.descriptors([task])[0]))
        self.assertIs(report["execution_authorized"], False)
        self.assertEqual(set(views), {r["request_sha256"] for r in rows})
        self.assertEqual(self.profile.selected_tasks_bytes, encode([task]))
        self.assertEqual(json.loads(self.profile.protocol_bytes), self.fixture.protocol)
        altered = copy.deepcopy(report)
        altered["requests"][0]["request_sha256"] = "0"*64
        with self.assertRaisesRegex(ValidationError, "academic_reconstruction_mismatch"):
            self.experiment.verify_reconstruction(altered)

    def test_invalid_profile_policy_and_request_metadata(self):
        from dataclasses import replace
        from auditor.models.integrity import encode
        from auditor.services.experiment import Experiment
        p = self.profile
        for changes in (dict(max_batch_seconds=1), dict(spacing_seconds=1),
                        dict(max_requests=p.policy.max_requests+1), dict(reserved_tokens=p.policy.reserved_tokens+1),
                        dict(minute_tokens=1), dict(paid_budget=1)):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                Experiment(replace(p, policy=replace(p.policy, **changes)), self.experiment.method)
        for field, value in (("reserved_tokens", True), ("request_bytes", 0),
                             ("payload_sha256", "invalid"), ("validator", "wrong")):
            report = self.experiment.validate_plan()
            report["requests"][0][field] = value
            raw = encode(report)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.subTest(field=field), self.assertRaises(ValidationError):
                Experiment(replace(p, preparation_bytes=raw, preparation_blob=pin),
                           self.experiment.method)

    def test_preparation_contract_binds_exact_order_coverage_and_source(self):
        from dataclasses import replace
        from auditor.models.integrity import encode
        from auditor.services.experiment import Experiment

        profile = self.profile
        report = self.experiment.validate_plan()
        self.assertNotIn("preparation_schema", self.fixture.document)
        self.assertNotIn("request_validators", report)
        self.assertEqual(report["version"], 2)
        self.assertEqual([(r["task_id"], r["validator"]) for r in report["requests"]],
                         [(tid, v.id) for tid in report["task_ids"] for v in profile.validators])
        candidates = [
            (dict(report, version=1), "experiment_preparation"),
            (dict(report, version=True), "experiment_preparation"),
            (dict(report, request_validators=[v.id for v in profile.validators]), "experiment_preparation"),
            (dict(report, experiment_id="another-experiment"), "experiment_preparation"),
            (dict(report, source_sha256="0"*64), "experiment_preparation"),
            (dict(report, requests=list(reversed(report["requests"]))), "academic_request_set"),
            (dict(report, requests=[report["requests"][0]] * len(report["requests"])), "academic_request_set"),
            (dict(report, requests=report["requests"][:-1]), "academic_request_set"),
        ]
        for changed, error in candidates:
            raw = encode(changed)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.subTest(error=error, changed=changed), self.assertRaisesRegex(ValidationError, error):
                Experiment(replace(profile, preparation_bytes=raw, preparation_blob=pin),
                           self.experiment.method)
        with self.assertRaisesRegex(ValidationError, "academic_request_set"):
            Experiment(replace(profile, validators=tuple(reversed(profile.validators))),
                       self.experiment.method)

    def test_approval_metadata_binds_exact_profile(self):
        from dataclasses import replace
        from auditor.models.integrity import encode
        from auditor.services.authorization import plan_from_approval
        from auditor.tests.fixtures import AcademicLiveFixture, IDENTITY
        fixture = AcademicLiveFixture()
        policy = self.profile.policy
        identity = replace(IDENTITY, actor="reviewer", workflow_id=1,
                           workflow_path=".github/workflows/test.yml")
        record = dict(fixture.approval, version=2, profile_blob=self.profile.profile_blob,
                      owner=identity.actor, requests=policy.max_requests,
                      reserved_tokens=policy.reserved_tokens, minute_tokens=policy.minute_tokens,
                      daily_tokens_available=policy.reserved_tokens,
                      daily_requests_available=policy.max_requests)
        kwargs = dict(identity=identity, experiment=self.experiment, now=fixture.now)
        plan = plan_from_approval(record, **kwargs)
        self.assertEqual(plan["attempts"], self.experiment.receipt_contexts()[1])
        self.assertEqual(plan["approval_ref"], "owner-approval-" + digest(encode(record)))
        self.assertEqual(plan["paid_budget"], 0)
        self.assertEqual(plan["provider_budgets"][policy.provider_id],
                         {"requests": policy.max_requests, "tokens": policy.reserved_tokens})
        unbound = dict(record, version=1)
        del unbound["profile_blob"]
        invalid = [unbound, dict(record, profile_blob="0"*64),
                   dict(record, paid_budget=1),
                   dict(record, reserved_tokens=policy.reserved_tokens+1),
                   dict(record, daily_requests_available=policy.max_requests-1),
                   dict(record, owner="other"), dict(record, rights_ref="offline-fixture")]
        for candidate in invalid:
            with self.subTest(candidate=candidate), self.assertRaises(ValidationError):
                plan_from_approval(candidate, **kwargs)
        other = replace(self.experiment, profile=replace(self.profile, profile_blob="f"*64))
        with self.assertRaisesRegex(ValidationError, "owner_approval_profile"):
            plan_from_approval(record, **dict(kwargs, experiment=other))
        with self.assertRaisesRegex(ValidationError, "owner_approval_window"):
            plan_from_approval(record, **dict(kwargs, now=record["expires_at"]))

    def test_profile_cannot_bind_another_journal(self):
        from dataclasses import replace
        from auditor.models.context import ExecutionContext
        from auditor.services.owner import compose_journal, journal_checks
        from auditor.tests.fixtures import STORAGE, IDENTITY, DEPLOYMENT, RUNTIME
        with self.assertRaisesRegex(ValidationError, "execution_identity_missing"):
            journal_checks(self.experiment)
        with self.assertRaisesRegex(ValidationError, "execution_storage_profile"):
            compose_journal(configuration=STORAGE, experiment=self.experiment)
        bound = replace(STORAGE, profile_blob=self.profile.profile_blob)
        with self.assertRaisesRegex(ValidationError, "execution_context_missing"):
            compose_journal(configuration=bound, experiment=self.experiment)
        context = ExecutionContext(IDENTITY, bound, "a"*64, DEPLOYMENT, RUNTIME)
        # Merely editing a configuration object cannot replace the independent pin.
        with self.assertRaisesRegex(ValidationError, "execution_storage_binding"):
            compose_journal(configuration=bound, context=context, experiment=self.experiment)

    def test_profile_bound_store_composes_with_independent_review(self):
        from dataclasses import replace
        from auditor.models.context import ExecutionContext
        from auditor.models.integrity import encode
        from auditor.services.owner import compose_journal
        from auditor.controllers.owner import OwnerController
        from auditor.tests.fixtures import STORAGE, IDENTITY, DEPLOYMENT, RUNTIME
        from dataclasses import asdict
        raw = encode({"schema": "experiment-infrastructure", "version": 2,
            "profile_blob": self.profile.profile_blob, "workflow": asdict(IDENTITY),
            "runtime": asdict(RUNTIME),
            "journal": {"remote": STORAGE.remote, "ref": "refs/heads/reviewed-profile", "genesis": "b"*64,
                        "git_timeout_seconds": STORAGE.git_timeout_seconds}})
        (self.root / "infrastructure.json").write_bytes(raw)
        deployment = replace(DEPLOYMENT, infrastructure_path=self.root / "infrastructure.json",
            infrastructure_sha256=digest(raw), profile_blob=self.profile.profile_blob,
            credential_ref=self.profile.validators[0].provider.credential_ref)
        configuration = replace(STORAGE, ref="refs/heads/reviewed-profile",
            genesis="b"*64, profile_blob=self.profile.profile_blob)
        context = ExecutionContext(IDENTITY, configuration, "a"*64, deployment, RUNTIME)
        # Composition does not contact the remote or authorize inference.
        store = compose_journal(configuration=configuration, experiment=self.experiment, context=context)
        owner = OwnerController(store, context=context, experiment=self.experiment)
        self.assertIs(owner.store, store)
        other = replace(self.experiment, profile=replace(self.profile, profile_blob="f"*64))
        with self.assertRaisesRegex(ValidationError, "execution_storage_profile"):
            OwnerController(store, context=context, experiment=other)
        _, attempts = self.experiment.receipt_contexts()
        identity = attempts[0]["identity"]
        store.checks.identity(identity)
        for key in ("request_sha256", "payload_sha256", "source_sha256", "tasks_sha256"):
            with self.subTest(key=key), self.assertRaisesRegex(ValidationError, "journal_profile_request"):
                store.checks.identity(dict(identity, **{key: "0"*64}))
        with self.assertRaisesRegex(ValidationError, "result_schema"):
            store.checks.result({"mode": "mock"}, {}, "a"*64)

    def test_profile_bound_journal_checks_genesis_and_every_snapshot(self):
        from dataclasses import replace
        from auditor.models.infrastructure import JournalConfiguration
        from auditor.models.integrity import encode
        from auditor.models.journal import initial_state
        from auditor.services.owner import journal_checks
        from auditor.storage.journal import GitJournal, PROFILE_FILE
        from auditor.tests.fixtures import IDENTITY, _fixture_store
        checks = journal_checks(self.experiment, IDENTITY)
        pin = self.profile.profile_blob
        def factory(*, remote, genesis):
            return GitJournal(checks=checks, configuration=JournalConfiguration(
                remote, "refs/heads/local-profile", genesis, 45, profile_blob=pin))
        root = self.root / "local-journal.git"
        root.mkdir()
        store = _fixture_store(root, factory=factory)
        self.assertEqual(store.read(), (store.genesis, initial_state()))
        for wrong in ("0"*64, None):
            with self.subTest(pin=wrong), self.assertRaises(ValidationError):
                GitJournal(checks=checks, configuration=replace(
                    store.configuration, profile_blob=wrong)).read()
        # A descendant cannot silently replace the immutable profile marker.
        blob = store._run_git(root, "hash-object", "-w", "--stdin",
            input_bytes=encode({"profile_blob": "0"*64})).decode().strip()
        entries = [line for line in store._run_git(root, "ls-tree", store.genesis).decode().splitlines()
                   if not line.endswith("\t"+PROFILE_FILE)]
        entries.append("100644 blob "+blob+"\t"+PROFILE_FILE)
        tree = store._run_git(root, "mktree", input_bytes=("\n".join(entries)+"\n").encode()).decode().strip()
        changed = store._run_git(root, "commit-tree", tree, "-p", store.genesis,
            "-m", "Tampered fixture").decode().strip()
        store._run_git(root, "update-ref", store.ref, changed)
        with self.assertRaisesRegex(ValidationError, "store_profile_binding"):
            store.read()

    def test_reconstructs_complete_current_profile_without_trial_evidence(self):
        from auditor.tests.profile_fixture import ProfileFixture
        with tempfile.TemporaryDirectory() as d:
            fixture = ProfileFixture(d, task_count=4)
            experiment = fixture.experiment
            report, prepared = experiment.reconstruct(fixture.source_stream, fixture.verify_node)
            self.assertEqual(report, fixture.document["preparation"])
            self.assertEqual(len(prepared), 12)
            self.assertEqual(set(experiment.reservations(prepared)),
                             {r["request_sha256"] for r in fixture.rows})
            self.assertEqual(len(experiment.receipt_contexts()[0]), 12)
            fixture.source_rows[0]["properties"]["description"] = "altered"
            with self.assertRaisesRegex(ValidationError, "fixture_description_binding"):
                experiment.reconstruct(fixture.source_stream, fixture.verify_node)

    def test_source_reconstruction_fails_on_missing_descriptors(self):
        with self.assertRaisesRegex(ValidationError, "source_missing"):
            self.experiment.reconstruct(lambda *a, **k: None, None)

    def test_profile_rejects_external_catalog_and_duplicate_validator_specifications(self):
        from auditor.tests.profile_fixture import blob
        for changes, error in (
                ({"preparation_schema": "experiment-preparation"}, "profile_schema"),
                ({"inputs": dict(self.fixture.document["inputs"], validator_snapshot={})},
                 "profile_schema"),
                ({"validators": {"cohort": "fixture", "ids": ["validator-a"]}},
                 "profile_validator_binding"),
                ({"validators": [*self.fixture.document["validators"],
                                  self.fixture.document["validators"][0]]},
                 "profile_validator_binding")):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as d:
                from pathlib import Path
                from shutil import copyfile
                root = Path(d)
                for ref in self.fixture.document["inputs"].values():
                    path = root / ref["path"]
                    path.parent.mkdir(parents=True, exist_ok=True)
                    copyfile(self.root / ref["path"], path)
                raw = json.dumps(dict(self.fixture.document, **changes)).encode()
                (root / self.entry["profile"]).write_bytes(raw)
                with self.assertRaisesRegex(ValidationError, error):
                    load_profile(self.entry["profile"], expected_blob=blob(raw),
                                            repository_root=root)

    def test_additional_current_profile_requires_only_explicit_reviewed_inputs(self):
        from pathlib import Path
        from shutil import copyfile
        from auditor import compose_experiment
        from auditor.protocols import academic_alignment
        from auditor.models.integrity import encode
        entry = self.entry
        doc = json.loads((self.root / entry["profile"]).read_bytes())
        ident = "another-experiment-fixture"
        doc["experiment_id"] = doc["preparation"]["experiment_id"] = ident

        def blob(raw):
            return digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for ref in doc["inputs"].values():
                target = root / ref["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                copyfile(self.root / ref["path"], target)
            path = (root / entry["profile"]).with_name(ident + ".json")
            raw = encode(doc)
            path.write_bytes(raw)
            other = compose_experiment(profile_path=path.relative_to(root).as_posix(),
                expected_blob=blob(raw), repository_root=root, method=academic_alignment)
            self.assertEqual(other.profile.experiment_id, ident)
            self.assertEqual(other.receipt_contexts(), self.experiment.receipt_contexts())
