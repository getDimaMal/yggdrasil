import unittest
from dataclasses import replace
from unittest.mock import patch

import pytest
from features.auditor.auditor_utils import ValidationError
from features.auditor.journal import JournalStorage
from features.auditor.models.context import ExecutionContext
from features.auditor.tests.fixtures import DEPLOYMENT, EXPERIMENT, IDENTITY, RUNTIME, STORAGE
from owner_controller import OwnerController
from pipeline_composition import compose_journal as configured_store
from pipeline_composition import compose_planning


class TestOwnerController(unittest.TestCase):
    def test_init_requires_reviewed_journal_checks(self):
        context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
        store = configured_store(context=context, experiment=EXPERIMENT)
        self.assertIs(OwnerController(store, context=context, experiment=EXPERIMENT).store, store)
        modified = replace(store.checks, activation=lambda *args, **kwargs: {})
        with self.assertRaisesRegex(ValidationError, "controller_store"):
            OwnerController(
                JournalStorage(checks=modified, configuration=STORAGE),
                context=context,
                experiment=EXPERIMENT,
            )

    def test_init_reuses_composed_planning_for_authorization(self):
        context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
        store = configured_store(context=context, experiment=EXPERIMENT)
        with patch(
            "features.auditor.auditor_composition.compose_planning", wraps=compose_planning
        ) as build:
            controller = OwnerController(store, context=context, experiment=EXPERIMENT)
        build.assert_called_once_with(EXPERIMENT)
        service = controller._service
        self.assertIs(service.authorization._planning, service.planning)

    def test_init_rejects_modified_execution_policy(self):
        from features.auditor.experiment import ExperimentService
        from features.auditor.tests.fixtures import EXPERIMENT
        from pipeline_composition import compose_journal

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


@pytest.mark.parametrize(
    "changes", [{"finalize_inventory": lambda *args, **kwargs: None}, {"max_artifact_bytes": 1}]
)
def test_owner_rejects_unreviewed_inventory_dependencies(changes):
    context = ExecutionContext(IDENTITY, STORAGE, "a" * 64, DEPLOYMENT, RUNTIME)
    store = configured_store(context=context, experiment=EXPERIMENT)
    modified = replace(store.checks, **changes)

    with pytest.raises(ValidationError, match="controller_store"):
        OwnerController(
            JournalStorage(checks=modified, configuration=STORAGE),
            context=context,
            experiment=EXPERIMENT,
        )
