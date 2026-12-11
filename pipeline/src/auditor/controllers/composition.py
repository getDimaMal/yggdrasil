"""Explicit historical composition; no implicit selection inside application services."""
from pathlib import Path
from auditor.config.loaders import load_experiment_profile
from auditor.protocols import academic_alignment
from auditor.services.experiment import Experiment
from auditor.services.owner import pilot_store as configured_store
from auditor.services.research import verify_research as verify_evidence


# This reviewed pin is independent of the profile and mutable release index.
# Updating the historical profile requires code review; it grants no live authority.
ROOT = Path(__file__).parents[4]
PROFILE_PATH = "data/reviews/manifests/wa-va-math-multi-agent-v1-profile.json"
PROFILE_BLOB = "641403e07a7b5b037d80b593e43857754929e61c85f75b266ec0cafc73496817"


def historical_experiment():
    profile = load_experiment_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB,
                                      repository_root=ROOT)
    return Experiment(profile, academic_alignment)


def pilot_store(*, configuration, context=None):
    return configured_store(configuration=configuration, context=context,
                            experiment=historical_experiment())


def verify_research():
    # The legacy release index is secondary lineage evidence, not the trust
    # source for the independently pinned historical profile.
    import json
    from validate_manifest import ROOT, MANIFEST
    from review import task_id
    manifest = json.loads((ROOT / MANIFEST).read_bytes())
    return verify_evidence(experiment=historical_experiment(), manifest=manifest, task_id=task_id)
