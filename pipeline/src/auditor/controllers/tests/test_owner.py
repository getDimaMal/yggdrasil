import unittest
from dataclasses import replace

from auditor.auditor_utils import ValidationError
from auditor.controllers.owner import OwnerController
from auditor.journal import GitJournal
from auditor.models.context import ExecutionContext
from auditor.owner_service import compose_journal as configured_store
from auditor.tests.fixtures import DEPLOYMENT, EXPERIMENT, IDENTITY, RUNTIME, STORAGE


class TestOwnerController(unittest.TestCase):
    def test_init_requires_reviewed_journal_checks(self):
        context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
        store = configured_store(context=context, experiment=EXPERIMENT)
        self.assertIs(OwnerController(store, context=context, experiment=EXPERIMENT).store, store)
        modified = replace(store.checks, activation=lambda *args, **kwargs: {})
        with self.assertRaisesRegex(ValidationError, "controller_store"):
            OwnerController(
                GitJournal(checks=modified, configuration=STORAGE),
                context=context,
                experiment=EXPERIMENT,
            )

    def test_init_rejects_unreviewed_inventory_finalizer(self):
        context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
        store = configured_store(context=context, experiment=EXPERIMENT)
        modified = replace(store.checks, finalize_inventory=lambda *args, **kwargs: None)
        with self.assertRaisesRegex(ValidationError, "controller_store"):
            OwnerController(
                GitJournal(checks=modified, configuration=STORAGE),
                context=context,
                experiment=EXPERIMENT,
            )

    def test_init_rejects_modified_execution_policy(self):
        from auditor.experiment import ExperimentService
        from auditor.owner_service import compose_journal
        from auditor.tests.fixtures import EXPERIMENT

        context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
        reviewed = EXPERIMENT
        changed = replace(
            reviewed.profile, policy=replace(reviewed.profile.policy, spacing_seconds=62)
        )
        unreviewed = ExperimentService(changed, reviewed.method)
        with self.assertRaisesRegex(ValidationError, "execution_profile_binding"):
            compose_journal(context=context, experiment=unreviewed)
        store = compose_journal(context=context, experiment=reviewed)
        with self.assertRaisesRegex(ValidationError, "execution_profile_binding"):
            OwnerController(store, context=context, experiment=unreviewed)

    def test_init_requires_explicit_experiment(self):
        context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
        with self.assertRaisesRegex(ValidationError, "execution_experiment_missing"):
            OwnerController(None, context=context)
