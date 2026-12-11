import copy
import json
import tempfile
import unittest
from unittest.mock import patch

from auditor.tests.fixtures import load_frozen_preparation, verify_reconstruction, RESERVED_TOKENS
from auditor.tests.fixtures import (frozen_receipt_views, profile_checkout,
    PROFILE, PROFILE_PATH, PROFILE_BLOB)
from auditor.config.loaders import load_experiment_profile
from auditor.models.integrity import digest
from auditor.models.contracts import ValidationError
from validate_research import historical_experiment

class AcademicPlanTests(unittest.TestCase):
    def test_pinned_manifest(self):
        report = load_frozen_preparation()
        self.assertEqual(len(report["new_requests"]), 8)
        self.assertEqual(sum(r["reserved_tokens"] for r in report["new_requests"]), RESERVED_TOKENS)
        self.assertEqual(verify_reconstruction(report), report)
        self.assertFalse(report["execution_authorized"])

    def test_modified_evidence_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = profile_checkout(directory)
            path = root / PROFILE["evidence"]["preparation"]["path"]
            path.write_bytes(path.read_bytes() + b" ")
            with patch("validate_research.ROOT", root):
                with self.assertRaisesRegex(ValidationError, "academic_evidence_digest"):
                    historical_experiment()

    def test_changed_reconstruction_rejected(self):
        for field in ("request_sha256", "reserved_tokens", "payload_sha256"):
            report = copy.deepcopy(load_frozen_preparation())
            report["new_requests"][0][field] = "changed"
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValidationError, "academic_reconstruction_mismatch"):
                    verify_reconstruction(report)


class AcademicReceiptTests(unittest.TestCase):
    def test_exact_frozen_metadata(self):
        views,attempts=frozen_receipt_views()
        self.assertEqual(len(views),8)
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
            evidence = root / PROFILE["evidence"]["preparation"]["path"]
            original = evidence.read_bytes()
            evidence.unlink()
            with patch("validate_research.ROOT", root):
                with self.assertRaisesRegex(ValidationError, "academic_evidence_digest"):
                    historical_experiment()
                evidence.write_bytes(original)
                snapshot = root / PROFILE["inputs"]["validator_snapshot"]["path"]
                snapshot.write_bytes(snapshot.read_bytes() + b" ")
                with self.assertRaisesRegex(ValidationError, "historical_config_digest"):
                    historical_experiment()

    def test_profile_pin_is_independent_of_subordinate_hashes(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            path = root / PROFILE_PATH
            doc = json.loads(path.read_bytes())
            doc["execution_policy"]["spacing_seconds"] += 1
            path.write_text(json.dumps(doc))
            with patch("validate_research.ROOT", root):
                with self.assertRaisesRegex(ValidationError, "profile_digest"):
                    historical_experiment()

    def test_profile_schema_and_version_are_explicit(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            path = root / PROFILE_PATH
            doc = json.loads(path.read_bytes())
            self.assertEqual(doc["schema"], "experiment-profile")
            self.assertEqual(doc["version"], 1)
            for changes in ({"schema": "unknown"}, {"version": 2},
                            {"version": True}, {"version": "1"}):
                raw = json.dumps(dict(doc, **changes)).encode()
                path.write_bytes(raw)
                pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
                with self.subTest(changes=changes), self.assertRaisesRegex(
                        ValidationError, "profile_schema"):
                    load_experiment_profile(PROFILE_PATH, expected_blob=pin,
                                            repository_root=root)

    def test_explicit_profile_selection_and_safe_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            path = root / PROFILE_PATH
            profile = load_experiment_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB,
                                              repository_root=root)
            self.assertEqual(profile, historical_experiment().profile)
            doc = json.loads(path.read_bytes())
            doc["experiment_id"] = "offline-fixture"
            raw = json.dumps(doc).encode()
            path.write_bytes(raw)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            other = load_experiment_profile(PROFILE_PATH, expected_blob=pin,
                                            repository_root=root)
            self.assertEqual(other.experiment_id, "offline-fixture")
            self.assertEqual(other.selected_tasks_bytes, profile.selected_tasks_bytes)
            doc["inputs"]["tasks"]["path"] = "data/../outside.json"
            raw = json.dumps(doc).encode()
            path.write_bytes(raw)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.assertRaisesRegex(ValidationError, "profile_path"):
                load_experiment_profile(PROFILE_PATH, expected_blob=pin,
                                        repository_root=root)

    def test_mismatched_profile_inputs_and_policy_are_rejected(self):
        from dataclasses import replace
        from auditor.services.experiment import Experiment
        experiment = historical_experiment()
        p = experiment.profile
        cases = (
            (dict(protocol_id="wrong"), "profile_validator_binding"),
            (dict(source_sha256="0"*64), "academic_evidence_scope"),
            (dict(task_sha256="0"*64), "profile_task_digest"),
            (dict(validators=p.validators[:-1]), "profile_validator_binding"),
            (dict(preparation_bytes=p.preparation_bytes + b" "), "profile_evidence_digest"),
            (dict(historical=replace(p.historical, history_bytes=p.historical.history_bytes + b" ")), "profile_evidence_digest"),
            (dict(policy=replace(p.policy, minute_tokens=p.policy.minute_tokens+1)), "academic_evidence_scope"),
            (dict(source_version="other"), "profile_source_version"),
        )
        for changes, error in cases:
            with self.subTest(changes=list(changes)), self.assertRaisesRegex(ValidationError, error):
                Experiment(replace(p, **changes), experiment.method)

    def test_explicit_source_reader_uses_pinned_version_and_url(self):
        experiment = historical_experiment()
        profile = experiment.profile
        def reader(consume, sha, *, url):
            self.assertEqual(sha, profile.source_sha256)
            self.assertEqual(url, profile.source_url)
            # Missing source descriptors must fail before any request is built.
        with patch("common.RELEASE", "unrelated-release"), self.assertRaisesRegex(ValidationError, "source_missing"):
            experiment.reconstruct(reader, lambda node, props, **kw: self.fail("unexpected record"))


class ProspectiveProfileTests(unittest.TestCase):
    def setUp(self):
        """Generate a one-task, offline-only current-format profile from pinned inputs."""
        from pathlib import Path
        from shutil import copyfile
        from auditor import compose_experiment
        from auditor.config.loaders import decode_historical_validator_snapshot
        from auditor.protocols import academic_alignment
        from validate_research import ROOT

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = root = Path(directory.name)

        def write(path, value):
            # Preserve the explicit validator ordering in the snapshot.
            raw = json.dumps(value, ensure_ascii=False).encode()
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            return digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)

        original = historical_experiment()
        policy = original.profile.policy
        inputs = {key: copy.deepcopy(ref) for key, ref in PROFILE["inputs"].items()
                  if key not in ("infrastructure", "validator_snapshot")}
        for ref in inputs.values():
            target = root / ref["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            copyfile(ROOT / ref["path"], target)
        snapshot = decode_historical_validator_snapshot(json.loads(
            (ROOT / PROFILE["inputs"]["validator_snapshot"]["path"]).read_bytes()))
        snapshot_path = "data/fixtures/validator-snapshot.json"
        inputs["validator_snapshot"] = {
            "path": snapshot_path, "git_blob_sha256": write(snapshot_path, snapshot)}
        task = original.frozen_tasks()[0]
        record = next(t for t in original.historical_preparation()["tasks"]
                      if t["task_id"] == task["task_id"])
        validators = list(snapshot["validators"])
        rows = [dict(row, task_id=task["task_id"], payload_sha256=record["payload_sha256"],
                     reserved_tokens=row["reservation_floor"] + policy.reservation_margin)
                for row in record["requests"]]
        ident = "prospective-test-fixture"
        doc = {
            "schema": "experiment-profile", "version": 2, "experiment_id": ident,
            "protocol_id": original.profile.protocol_id, "scope": original.profile.scope,
            "preparation_schema": "experiment-preparation", "inputs": inputs,
            "validators": {"cohort": PROFILE["validators"]["cohort"], "ids": validators},
            "execution_policy": dict(PROFILE["execution_policy"],
                reserved_tokens=sum(r["reserved_tokens"] for r in rows),
                minute_tokens=policy.minute_tokens, daily_tokens=policy.daily_tokens,
                max_requests=len(rows), paid_budget=0),
            "preparation": {
                "schema": "experiment-preparation", "version": 1, "mode": "prepared_plan",
                "experiment_id": ident, "source_sha256": original.profile.source_sha256,
                "task_ids": [task["task_id"]],
                "descriptor_count": len(academic_alignment.descriptors([task])[0]),
                "request_validators": validators, "new_requests": rows,
                "provider_calls": 0, "canonical_changes": 0, "execution_authorized": False}}
        path = "data/fixtures/experiment-profile.json"
        self.entry = {"profile": path, "git_blob_sha256": write(path, doc)}
        self.experiment = compose_experiment(profile_path=path,
            expected_blob=self.entry["git_blob_sha256"], repository_root=root,
            method=academic_alignment)
        self.profile = self.experiment.profile

    def test_profile_is_independent_of_completed_results(self):
        from pathlib import Path
        from shutil import copyfile
        from auditor import compose_experiment
        from auditor.protocols import academic_alignment
        from auditor.models.context import ExperimentProfile
        entry = self.entry
        doc = json.loads((self.root / entry["profile"]).read_bytes())
        self.assertIs(type(self.profile), ExperimentProfile)
        self.assertIs(type(historical_experiment().profile), ExperimentProfile)
        self.assertNotIn("evidence", doc)
        self.assertIsNone(self.profile.historical)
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
        report = self.experiment.load_frozen_preparation()
        views, attempts = self.experiment.frozen_receipt_views()
        historical = historical_experiment()
        task = historical.frozen_tasks()[0]
        original = next(t for t in historical.historical_preparation()["tasks"]
                        if t["task_id"] == task["task_id"])
        count = len(original["requests"])
        self.assertEqual((len(views), len(attempts), p.max_requests), (count, count, count))
        self.assertEqual(sum(r["reserved_tokens"] for r in attempts), p.reserved_tokens)
        self.assertEqual(max(r["reserved_tokens"] for r in attempts),
                         max(r["reservation_floor"] for r in original["requests"]) + p.reservation_margin)
        self.assertEqual(p.paid_budget, 0)
        self.assertEqual(report["descriptor_count"], len(self.experiment.method.descriptors([task])[0]))
        self.assertIs(report["execution_authorized"], False)
        self.assertEqual(set(views), {r["request_sha256"] for r in original["requests"]})
        self.assertEqual(self.profile.selected_tasks_bytes, encode([task]))
        self.assertEqual(self.profile.protocol_bytes, historical.profile.protocol_bytes)
        self.assertEqual(len(historical.frozen_receipt_views()[0]), 8)
        altered = copy.deepcopy(report)
        altered["new_requests"][0]["request_sha256"] = "0"*64
        with self.assertRaisesRegex(ValidationError, "academic_reconstruction_mismatch"):
            self.experiment.verify_reconstruction(altered)

    def test_invalid_prospective_policy_and_request_metadata(self):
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
            report = self.experiment.load_frozen_preparation()
            report["new_requests"][0][field] = value
            raw = encode(report)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.subTest(field=field), self.assertRaises(ValidationError):
                Experiment(replace(p, preparation_bytes=raw, preparation_blob=pin),
                           self.experiment.method)

    def test_prospective_approval_metadata_binds_exact_profile(self):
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
        self.assertEqual(plan["attempts"], self.experiment.frozen_receipt_views()[1])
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

    def test_prospective_profile_cannot_bind_old_journal(self):
        from dataclasses import replace
        from auditor.models.context import ExecutionContext
        from auditor.services.owner import pilot_store, store_checks
        from auditor.tests.fixtures import STORAGE, IDENTITY, DEPLOYMENT
        with self.assertRaisesRegex(ValidationError, "execution_identity_missing"):
            store_checks(self.experiment)
        with self.assertRaisesRegex(ValidationError, "execution_storage_profile"):
            pilot_store(configuration=STORAGE, experiment=self.experiment)
        bound = replace(STORAGE, profile_blob=self.profile.profile_blob)
        with self.assertRaisesRegex(ValidationError, "execution_context_missing"):
            pilot_store(configuration=bound, experiment=self.experiment)
        context = ExecutionContext(IDENTITY, bound, "a"*64, DEPLOYMENT)
        # Merely editing a configuration object cannot replace the independent pin.
        with self.assertRaisesRegex(ValidationError, "execution_storage_binding"):
            pilot_store(configuration=bound, context=context, experiment=self.experiment)

    def test_profile_bound_store_composes_with_independent_review(self):
        from dataclasses import replace
        from auditor.models.context import ExecutionContext
        from auditor.models.integrity import encode
        from auditor.services.owner import pilot_store
        from auditor.controllers.owner import OwnerController
        from auditor.tests.fixtures import STORAGE, IDENTITY, DEPLOYMENT
        raw = encode({"remote": STORAGE.remote, "ref": "refs/heads/reviewed-profile",
            "genesis": "b"*64, "profile_blob": self.profile.profile_blob})
        (self.root / "storage.json").write_bytes(raw)
        deployment = replace(DEPLOYMENT, storage_path=self.root / "storage.json",
            storage_sha256=digest(raw), profile_blob=self.profile.profile_blob,
            credential_ref=self.profile.validators[0].provider.key_name)
        configuration = replace(STORAGE, ref="refs/heads/reviewed-profile",
            genesis="b"*64, profile_blob=self.profile.profile_blob)
        context = ExecutionContext(IDENTITY, configuration, "a"*64, deployment)
        # Composition does not contact the remote or authorize inference.
        store = pilot_store(configuration=configuration, experiment=self.experiment, context=context)
        owner = OwnerController(store, context=context, experiment=self.experiment)
        self.assertIs(owner.store, store)
        other = replace(self.experiment, profile=replace(self.profile, profile_blob="f"*64))
        with self.assertRaisesRegex(ValidationError, "execution_storage_profile"):
            OwnerController(store, context=context, experiment=other)
        _, attempts = self.experiment.frozen_receipt_views()
        identity = attempts[0]["identity"]
        store.checks.identity(identity)
        for key in ("request_sha256", "payload_sha256", "source_sha256", "tasks_sha256"):
            with self.subTest(key=key), self.assertRaisesRegex(ValidationError, "journal_profile_request"):
                store.checks.identity(dict(identity, **{key: "0"*64}))
        with self.assertRaisesRegex(ValidationError, "result_schema"):
            store.checks.result({"mode": "offline_mock"}, {}, "a"*64)

    def test_profile_bound_journal_checks_genesis_and_every_snapshot(self):
        from dataclasses import replace
        from auditor.models.context import StoreConfiguration
        from auditor.models.integrity import encode
        from auditor.models.reservation import initial
        from auditor.services.owner import store_checks
        from auditor.storages.store import GitReservationStore, PROFILE_FILE
        from auditor.tests.fixtures import IDENTITY, _fixture_store
        checks = store_checks(self.experiment, IDENTITY)
        pin = self.profile.profile_blob
        def factory(*, remote, genesis):
            return GitReservationStore(checks=checks, configuration=StoreConfiguration(
                remote, "refs/heads/local-profile", genesis, profile_blob=pin))
        root = self.root / "local-journal.git"
        root.mkdir()
        store = _fixture_store(root, factory=factory)
        self.assertEqual(store.read(), (store.genesis, initial()))
        for wrong in ("0"*64, None):
            with self.subTest(pin=wrong), self.assertRaises(ValidationError):
                GitReservationStore(checks=checks, configuration=replace(
                    store.configuration, profile_blob=wrong)).read()
        # A descendant cannot silently replace the immutable profile marker.
        blob = store._git(root, "hash-object", "-w", "--stdin",
            input_bytes=encode({"profile_blob": "0"*64})).decode().strip()
        entries = [line for line in store._git(root, "ls-tree", store.genesis).decode().splitlines()
                   if not line.endswith("\t"+PROFILE_FILE)]
        entries.append("100644 blob "+blob+"\t"+PROFILE_FILE)
        tree = store._git(root, "mktree", input_bytes=("\n".join(entries)+"\n").encode()).decode().strip()
        changed = store._git(root, "commit-tree", tree, "-p", store.genesis,
            "-m", "Tampered fixture").decode().strip()
        store._git(root, "update-ref", store.ref, changed)
        with self.assertRaisesRegex(ValidationError, "store_profile_binding"):
            store.read()

    def test_source_reconstruction_fails_on_missing_descriptors(self):
        with self.assertRaisesRegex(ValidationError, "source_missing"):
            self.experiment.reconstruct(lambda *a, **k: None, None)
        with self.assertRaisesRegex(ValidationError, "historical_evidence_required"):
            self.experiment.reconstruct_historical(
                lambda *a, **k: self.fail("historical reader invoked"), None)

    def test_current_profile_cannot_use_legacy_validator_schema(self):
        from pathlib import Path
        from shutil import copyfile
        entry = self.entry
        doc = json.loads((self.root / entry["profile"]).read_bytes())
        self.assertEqual(doc["version"], 2)
        snapshot = json.loads((self.root / doc["inputs"]["validator_snapshot"]["path"]).read_bytes())
        self.assertEqual(snapshot["schema"], "validator-config-snapshot")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for ref in doc["inputs"].values():
                path = root / ref["path"]
                path.parent.mkdir(parents=True, exist_ok=True)
                copyfile(self.root / ref["path"], path)
            doc["inputs"]["validator_snapshot"] = copy.deepcopy(PROFILE["inputs"]["validator_snapshot"])
            path = root / doc["inputs"]["validator_snapshot"]["path"]
            from validate_research import ROOT
            path.parent.mkdir(parents=True, exist_ok=True)
            copyfile(ROOT / doc["inputs"]["validator_snapshot"]["path"], path)
            raw = json.dumps(doc).encode()
            profile_path = root / entry["profile"]
            profile_path.write_bytes(raw)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.assertRaisesRegex(ValidationError, "historical_config_schema"):
                load_experiment_profile(entry["profile"], expected_blob=pin, repository_root=root)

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
            self.assertIsNone(other.profile.historical)
            self.assertEqual(other.frozen_receipt_views(), self.experiment.frozen_receipt_views())
