"""Compose an explicitly supplied profile and scientific method."""
from auditor.config.loaders import load_experiment_profile
from auditor.services.experiment import Experiment


def compose_experiment(*, profile_path, expected_blob, repository_root, method):
    """Read independently reviewed inputs; composition grants no live authority."""
    profile = load_experiment_profile(profile_path, expected_blob=expected_blob,
                                      repository_root=repository_root)
    return Experiment(profile, method)
