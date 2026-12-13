"""Compose an explicitly supplied profile and scientific method."""
from auditor.manifests import load_profile, load_infrastructure
from auditor.models.context import ExecutionContext
from auditor.services.experiment import Experiment


def compose_experiment(*, profile_path, expected_blob, repository_root, method):
    """Read independently reviewed inputs; composition grants no live authority."""
    profile = load_profile(profile_path, expected_blob=expected_blob,
                                      repository_root=repository_root)
    return Experiment(profile, method)


def compose_context(*, deployment, reviewed_revision):
    """Resolve the independently reviewed infrastructure for one code revision."""
    identity, journal, runtime = load_infrastructure(deployment, reviewed_revision=reviewed_revision)
    return ExecutionContext(identity, journal, reviewed_revision, deployment, runtime)
