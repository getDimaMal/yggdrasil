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
