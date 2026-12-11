from dataclasses import replace
import unittest
from auditor.models.context import ExecutionContext
from auditor.models.integrity import ValidationError
from auditor.storage.journal import GitReservationStore
from auditor.controllers.owner import OwnerController
from auditor.services.owner import compose_reservation_store as configured_store
from auditor.tests.fixtures import EXPERIMENT
from auditor.tests.fixtures import IDENTITY, STORAGE, DEPLOYMENT, RUNTIME

class OwnerControllerTests(unittest.TestCase):
    def test_owner_controller_requires_reviewed_store_policy(self):
        context=ExecutionContext(IDENTITY,STORAGE,"a"*64,DEPLOYMENT,RUNTIME)
        store = configured_store(configuration=STORAGE,context=context,experiment=EXPERIMENT)
        self.assertIs(OwnerController(store,context=context,experiment=EXPERIMENT).store, store)
        modified = replace(store.checks, gate=lambda *args, **kwargs: {})
        with self.assertRaisesRegex(ValidationError, "controller_store"):
            OwnerController(GitReservationStore(checks=modified,configuration=STORAGE),context=context,experiment=EXPERIMENT)

    def test_controller_and_runner_import_without_io(self):
        # Both trust-boundary modules must remain importable after refactoring.
        import importlib
        from unittest.mock import patch
        with patch("subprocess.run", side_effect=AssertionError("unexpected subprocess")):
            controller=importlib.import_module("auditor.controllers.owner")
            runner=importlib.import_module("auditor.controllers.runner")
        self.assertTrue(callable(controller.OwnerController))
        self.assertTrue(callable(runner.main))
        service=importlib.import_module("auditor.services.runner")
        self.assertTrue(callable(service.wait_for_claim))


    def test_execution_context_binds_reviewed_workflow_and_storage(self):
        from auditor import compose_execution_context
        context = compose_execution_context(deployment=DEPLOYMENT, reviewed_revision="a"*64)
        self.assertEqual(context, ExecutionContext(IDENTITY, STORAGE, "a"*64, DEPLOYMENT, RUNTIME))
        store = configured_store(configuration=STORAGE, context=context, experiment=EXPERIMENT)
        altered = replace(context, identity=replace(IDENTITY, workflow_id=IDENTITY.workflow_id+1))
        with self.assertRaisesRegex(ValidationError, "execution_workflow_binding"):
            configured_store(configuration=STORAGE, context=altered, experiment=EXPERIMENT)
        with self.assertRaisesRegex(ValidationError, "execution_workflow_binding"):
            OwnerController(store, context=altered, experiment=EXPERIMENT)
        altered_runtime = replace(context, runtime=replace(RUNTIME, claim_poll_seconds=2))
        with self.assertRaisesRegex(ValidationError, "execution_runtime_binding"):
            configured_store(configuration=STORAGE, context=altered_runtime, experiment=EXPERIMENT)
        with self.assertRaisesRegex(ValidationError, "execution_runtime_binding"):
            OwnerController(store, context=altered_runtime, experiment=EXPERIMENT)

    def test_owner_rejects_modified_execution_policy(self):
        from auditor.tests.fixtures import EXPERIMENT
        from auditor.services.experiment import Experiment
        from auditor.services.owner import compose_reservation_store
        context = ExecutionContext(IDENTITY, STORAGE, "a"*64, DEPLOYMENT, RUNTIME)
        reviewed = EXPERIMENT
        changed = replace(reviewed.profile, policy=replace(reviewed.profile.policy, spacing_seconds=62))
        unreviewed = Experiment(changed, reviewed.method)
        with self.assertRaisesRegex(ValidationError, "execution_profile_binding"):
            compose_reservation_store(configuration=STORAGE, context=context, experiment=unreviewed)
        store = compose_reservation_store(configuration=STORAGE, context=context, experiment=reviewed)
        with self.assertRaisesRegex(ValidationError, "execution_profile_binding"):
            OwnerController(store, context=context, experiment=unreviewed)


class ExperimentCompositionTests(unittest.TestCase):
    def test_explicit_profile_composition(self):
        from auditor import compose_experiment
        from auditor.protocols import academic_alignment
        from auditor.tests.fixtures import PROFILE_ROOT as ROOT, PROFILE_PATH, PROFILE_BLOB
        original = EXPERIMENT
        self.assertEqual(compose_experiment(profile_path=PROFILE_PATH,
            expected_blob=PROFILE_BLOB, repository_root=ROOT, method=academic_alignment), original)
        with self.assertRaisesRegex(ValidationError, "profile_digest"):
            compose_experiment(profile_path=PROFILE_PATH, expected_blob="0"*64,
                repository_root=ROOT, method=academic_alignment)

    def test_execution_requires_explicit_experiment(self):
        from auditor.controllers.runner import main
        context = ExecutionContext(IDENTITY, STORAGE, "a"*64, DEPLOYMENT, RUNTIME)
        with self.assertRaisesRegex(ValidationError, "execution_experiment_missing"):
            OwnerController(None, context=context)
        with self.assertRaisesRegex(ValidationError, "execution_experiment_missing"):
            main(context=context)

    def test_selection_of_another_reviewed_profile_is_external(self):
        import json
        import tempfile
        from auditor import compose_experiment
        from auditor.protocols import academic_alignment
        from auditor.models.integrity import digest
        from auditor.tests.fixtures import profile_checkout, PROFILE_PATH, PROFILE_BLOB
        original = EXPERIMENT
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            path = root / PROFILE_PATH
            doc = json.loads(path.read_bytes())
            doc["experiment_id"] = doc["preparation"]["experiment_id"] = "offline-fixture"
            raw = json.dumps(doc).encode()
            path.write_bytes(raw)
            with self.assertRaisesRegex(ValidationError, "profile_digest"):
                compose_experiment(profile_path=PROFILE_PATH, expected_blob=PROFILE_BLOB,
                    repository_root=root, method=academic_alignment)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            other = compose_experiment(profile_path=PROFILE_PATH, expected_blob=pin,
                repository_root=root, method=academic_alignment)
            self.assertEqual(other.profile.experiment_id, "offline-fixture")
            self.assertEqual(other.frozen_receipt_views(), original.frozen_receipt_views())
            self.assertEqual(EXPERIMENT, original)


class RuntimeInputBoundsTests(unittest.TestCase):
    def test_activation_and_event_reads_are_bounded(self):
        from pathlib import Path
        import tempfile
        from auditor.controllers.runner import read_activation
        from auditor.services.authorization import MAX_CONFIG_BYTES
        from auditor.adapters.github import read_event, MAX_EVENT_BYTES
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for reader, limit, code in (
                    (read_activation, MAX_CONFIG_BYTES, "academic_activation_config"),
                    (read_event, MAX_EVENT_BYTES, "runtime_event_file")):
                path = root / "input.json"
                path.write_bytes(b"{}")
                self.assertEqual(reader(path), b"{}" if reader is read_activation else {})
                link = root / "link.json"
                link.symlink_to(path)
                with self.assertRaisesRegex(ValidationError, code):
                    reader(link)
                link.unlink()
                with path.open("wb") as stream:
                    stream.truncate(limit+1)
                with self.assertRaisesRegex(ValidationError, code):
                    reader(path)
