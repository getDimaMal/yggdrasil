"""Bind experiment services to reviewed journal and workflow operations."""

from auditor import journal
from auditor.adapters.github import validate_observation, verify_runner_context
from auditor.experiment import ExperimentAuthorizationService, ExperimentPlanningService


def compose_planning(experiment):
    return ExperimentPlanningService(experiment, journal)


def compose_authorization(experiment):
    return ExperimentAuthorizationService(
        compose_planning(experiment),
        validate_observation=validate_observation,
        verify_runner_context=verify_runner_context,
    )
