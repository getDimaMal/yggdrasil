"""Compose cooperating Auditor components using externally supplied inventory operations."""

from dataclasses import dataclass

from . import journal
from .auditor_utils import require
from .execution import (
    ExecutionPublicationService,
    ExecutionRunnerService,
    ExecutionService,
    GitHubAdapter,
    verify_runner_context,
)
from .experiment import (
    MAX_CONFIG_BYTES,
    ExperimentAuthorizationService,
    ExperimentManifestService,
    ExperimentPlanningService,
    ExperimentService,
    require_profile_storage,
    require_reviewed_profile,
)
from .journal import JournalChecks, JournalStorage
from .models.context import ExecutionContext
from .models.infrastructure import WorkflowIdentity
from .models.receipts import RESULT_SCHEMA
from .owner_service import OwnerService


def compose_planning(experiment):
    return ExperimentPlanningService(experiment, journal)


def compose_github():
    return GitHubAdapter(journal)


def compose_publication():
    return ExecutionPublicationService(compose_github().verify_observation_continuity, journal)


def compose_experiment_services(experiment, *, github=None):
    planning = compose_planning(experiment)
    github = compose_github() if github is None else github
    authorization = ExperimentAuthorizationService(
        planning,
        validate_observation=github.validate_observation,
        verify_runner_context=verify_runner_context,
    )
    return planning, authorization


def compose_authorization(experiment):
    return compose_experiment_services(experiment)[1]


@dataclass(frozen=True)
class _ResultCheck:
    experiment: ExperimentService
    identity: WorkflowIdentity | None = None

    def __call__(self, bundle, batch, claim_commit):
        require(
            isinstance(bundle, dict)
            and bundle.get("schema") == RESULT_SCHEMA
            and bundle.get("mode") == "live",
            "result_schema",
        )
        require(type(self.identity) is WorkflowIdentity, "execution_identity_missing")
        return compose_publication().validate_live_bundle(
            bundle, batch, claim_commit, identity=self.identity, experiment=self.experiment
        )


@dataclass(frozen=True)
class _IdentityCheck:
    experiment: ExperimentService

    def __call__(self, identity):
        return compose_planning(self.experiment).validate_identity(identity)


@dataclass(frozen=True)
class _ActivationCheck:
    experiment: ExperimentService
    identity: WorkflowIdentity

    def __call__(self, config, reservation, batch):
        return compose_authorization(self.experiment).validate_activation_record(
            config, reservation, batch, identity=self.identity
        )


def journal_checks(experiment, identity, *, finalize_inventory, max_artifact_bytes):
    """Bind immutable, explicitly selected verification dependencies."""
    require(type(identity) is WorkflowIdentity, "execution_identity_missing")
    return JournalChecks(
        _IdentityCheck(experiment),
        _ResultCheck(experiment, identity),
        _ActivationCheck(experiment, identity),
        finalize_inventory,
        max_artifact_bytes,
    )


def compose_journal(*, experiment, context, checks):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require_profile_storage(context.journal, experiment)
    identity, journal, runtime = ExperimentManifestService.load_infrastructure(
        context.deployment, reviewed_revision=context.reviewed_revision
    )
    require(context.journal == journal, "execution_storage_binding")
    require(context.identity == identity, "execution_workflow_binding")
    require(context.runtime == runtime, "execution_runtime_binding")
    require_reviewed_profile(experiment, context.deployment)
    return JournalStorage(checks=checks, configuration=journal)


def compose_owner(store, *, experiment, context, expected_checks):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require(type(experiment) is ExperimentService, "execution_experiment_missing")
    github = compose_github()
    planning, authorization = compose_experiment_services(experiment, github=github)
    return OwnerService(
        store,
        experiment=experiment,
        context=context,
        planning=planning,
        authorization=authorization,
        expected_checks=expected_checks,
        github=github,
        publication=ExecutionPublicationService(github.verify_observation_continuity, journal),
    )


def compose_runner(experiment, *, compose_store):
    planning, authorization = compose_experiment_services(experiment)
    return ExecutionRunnerService(
        experiment,
        ExecutionService(experiment, planning),
        authorization,
        compose_store=compose_store,
        max_config_bytes=MAX_CONFIG_BYTES,
        review_profile=require_reviewed_profile,
    )
