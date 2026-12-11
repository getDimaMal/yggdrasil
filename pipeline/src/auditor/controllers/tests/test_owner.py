from dataclasses import replace
import unittest
from auditor.models.context import ExecutionContext
from auditor.models.contracts import ValidationError
from auditor.storages.store import GitReservationStore
from auditor.controllers.owner import OwnerController
from auditor.controllers.composition import pilot_store as configured_store
from auditor.tests.support.deployment import IDENTITY, STORAGE

class OwnerControllerTests(unittest.TestCase):
    def test_owner_controller_requires_reviewed_store_policy(self):
        context=ExecutionContext(IDENTITY,STORAGE,"a"*64)
        store = configured_store(configuration=STORAGE,context=context)
        self.assertIs(OwnerController(store,context=context).store, store)
        modified = replace(store.checks, gate=lambda *args, **kwargs: {})
        with self.assertRaisesRegex(ValidationError, "controller_store"):
            OwnerController(GitReservationStore(checks=modified,configuration=STORAGE),context=context)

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


    def test_owner_rejects_modified_historical_execution_policy(self):
        from auditor.controllers.composition import historical_experiment
        from auditor.services.experiment import Experiment
        from auditor.services.owner import pilot_store
        context = ExecutionContext(IDENTITY, STORAGE, "a"*64)
        reviewed = historical_experiment()
        changed = replace(reviewed.profile, policy=replace(reviewed.profile.policy, spacing_seconds=1))
        unreviewed = Experiment(changed, reviewed.method)
        store = pilot_store(configuration=STORAGE, context=context, experiment=unreviewed)
        with self.assertRaisesRegex(ValidationError, "controller_store"):
            OwnerController(store, context=context)


class ExperimentCompositionTests(unittest.TestCase):
    def setUp(self):
        from auditor.config.loaders import load_experiment_registry
        self.registry = load_experiment_registry()
        self.ident = self.registry["historical_experiment"]

    def test_explicit_registered_selection(self):
        from auditor.controllers.composition import compose_experiment, historical_experiment
        self.assertEqual(compose_experiment(self.ident), historical_experiment())
        with self.assertRaisesRegex(ValidationError, "experiment_not_registered"):
            compose_experiment("unregistered-fixture")

    def test_registry_integrity_and_schema(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from auditor.config.loaders import EXPERIMENTS_CONFIG, load_experiment_registry
        from auditor.models.integrity import digest
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "experiments.json"
            path.write_bytes(EXPERIMENTS_CONFIG.read_bytes() + b" ")
            with patch("auditor.config.loaders.EXPERIMENTS_CONFIG", path):
                with self.assertRaisesRegex(ValidationError, "experiment_registry_digest"):
                    load_experiment_registry()
                for changes in ({"schema": "unknown"}, {"version": 2}, {"version": True},
                                {"historical_experiment": "unregistered-fixture"}):
                    raw = json.dumps(dict(self.registry, **changes)).encode()
                    path.write_bytes(raw)
                    pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
                    with patch("auditor.config.loaders.EXPERIMENTS_BLOB", pin):
                        with self.assertRaisesRegex(ValidationError, "experiment_registry_"):
                            load_experiment_registry()

    def test_reviewed_registry_can_select_second_profile_without_code_changes(self):
        import copy
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from auditor.controllers.composition import compose_experiment, historical_experiment
        from auditor.models.integrity import digest
        from auditor.tests.support.experiment import profile_checkout, PROFILE_PATH

        def blob(raw):
            return digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)

        original = historical_experiment()
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            profile = json.loads((root / PROFILE_PATH).read_bytes())
            profile["experiment_id"] = "offline-fixture"
            path = (root / PROFILE_PATH).with_name("offline-fixture-profile.json")
            raw = json.dumps(profile).encode()
            path.write_bytes(raw)
            registry = copy.deepcopy(self.registry)
            registry["experiments"]["offline-fixture"] = {
                "method": "academic-alignment", "profile": path.relative_to(root).as_posix(),
                "git_blob_sha256": blob(raw)}
            registry_path = Path(d) / "experiments.json"

            def write_registry():
                raw = json.dumps(registry).encode()
                registry_path.write_bytes(raw)
                return blob(raw)

            with patch("auditor.controllers.composition.ROOT", root), \
                 patch("auditor.config.loaders.EXPERIMENTS_CONFIG", registry_path), \
                 patch("auditor.config.loaders.EXPERIMENTS_BLOB", write_registry()):
                alternative = compose_experiment("offline-fixture")
                self.assertEqual(alternative.profile.experiment_id, "offline-fixture")
                self.assertEqual(alternative.frozen_receipt_views(), original.frozen_receipt_views())
                self.assertEqual(historical_experiment(), original)
                # Recomputing a subordinate reference cannot bypass the registry pin.
                registry["experiments"]["offline-fixture"]["method"] = "unknown"
                changed_pin = write_registry()
                with self.assertRaisesRegex(ValidationError, "experiment_registry_digest"):
                    compose_experiment("offline-fixture")
                with patch("auditor.config.loaders.EXPERIMENTS_BLOB", changed_pin):
                    with self.assertRaisesRegex(ValidationError, "experiment_method_unsupported"):
                        compose_experiment("offline-fixture")
                registry["experiments"]["offline-fixture"] = dict(
                    registry["experiments"][self.ident])
                with patch("auditor.config.loaders.EXPERIMENTS_BLOB", write_registry()):
                    with self.assertRaisesRegex(ValidationError, "experiment_registry_binding"):
                        compose_experiment("offline-fixture")
