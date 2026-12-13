from dataclasses import replace
import unittest
from auditor.models.context import ExecutionContext
from auditor.models.integrity import ValidationError
from auditor.storage.journal import GitJournal
from auditor.controllers.owner import OwnerController
from auditor.services.owner import compose_journal as configured_store
from auditor.tests.fixtures import EXPERIMENT
from auditor.tests.fixtures import IDENTITY
from auditor.tests.fixtures import STORAGE
from auditor.tests.fixtures import DEPLOYMENT
from auditor.tests.fixtures import RUNTIME


class TestOwnerController(unittest.TestCase):
    def test_init_requires_reviewed_journal_checks(self):
        context=ExecutionContext(IDENTITY,STORAGE,"a"*64,DEPLOYMENT,RUNTIME)
        store = configured_store(configuration=STORAGE,context=context,experiment=EXPERIMENT)
        self.assertIs(OwnerController(store,context=context,experiment=EXPERIMENT).store, store)
        modified = replace(store.checks, activation=lambda *args, **kwargs: {})
        with self.assertRaisesRegex(ValidationError, "controller_store"):
            OwnerController(GitJournal(checks=modified,configuration=STORAGE),context=context,experiment=EXPERIMENT)

    def test_init_rejects_modified_execution_policy(self):
        from auditor.tests.fixtures import EXPERIMENT
        from auditor.services.experiment import Experiment
        from auditor.services.owner import compose_journal
        context = ExecutionContext(IDENTITY, STORAGE, "a"*64, DEPLOYMENT, RUNTIME)
        reviewed = EXPERIMENT
        changed = replace(reviewed.profile, policy=replace(reviewed.profile.policy, spacing_seconds=62))
        unreviewed = Experiment(changed, reviewed.method)
        with self.assertRaisesRegex(ValidationError, "execution_profile_binding"):
            compose_journal(configuration=STORAGE, context=context, experiment=unreviewed)
        store = compose_journal(configuration=STORAGE, context=context, experiment=reviewed)
        with self.assertRaisesRegex(ValidationError, "execution_profile_binding"):
            OwnerController(store, context=context, experiment=unreviewed)

    def test_init_requires_explicit_experiment(self):
        context = ExecutionContext(IDENTITY, STORAGE, "a"*64, DEPLOYMENT, RUNTIME)
        with self.assertRaisesRegex(ValidationError, "execution_experiment_missing"):
            OwnerController(None, context=context)
