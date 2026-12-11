"""Compose an explicitly supplied profile and scientific method."""
from auditor.config.loaders import load_experiment_profile, load_reviewed_infrastructure
from auditor.models.context import ExecutionContext
from auditor.services.experiment import Experiment


def compose_experiment(*, profile_path, expected_blob, repository_root, method):
    """Read independently reviewed inputs; composition grants no live authority."""
    profile = load_experiment_profile(profile_path, expected_blob=expected_blob,
                                      repository_root=repository_root)
    return Experiment(profile, method)


def compose_execution_context(*, deployment, reviewed_revision):
    """Resolve the independently reviewed infrastructure for one code revision."""
    identity, storage, runtime = load_reviewed_infrastructure(deployment)
    return ExecutionContext(identity, storage, reviewed_revision, deployment, runtime)
