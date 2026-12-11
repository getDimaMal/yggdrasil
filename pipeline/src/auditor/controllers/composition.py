"""Compose reviewed experiment profiles with supported scientific methods."""
from pathlib import Path
from auditor.config.loaders import load_experiment_profile, load_experiment_registry
from auditor.models.integrity import require
from auditor.models.context import ExperimentProfile
from auditor.protocols import academic_alignment
from auditor.services.experiment import Experiment
from auditor.services.owner import pilot_store as configured_store
from auditor.services.research import verify_research as verify_evidence


ROOT = Path(__file__).parents[4]


def _compose(experiment_id, registry):
    entries = registry["experiments"]
    require(isinstance(experiment_id, str) and experiment_id in entries,
            "experiment_not_registered")
    reference = entries[experiment_id]
    # Explicit code-supported scientific methods, not arbitrary import paths.
    methods = {"academic-alignment": academic_alignment}
    require(reference["method"] in methods, "experiment_method_unsupported")
    profile = load_experiment_profile(reference["profile"],
        expected_blob=reference["git_blob_sha256"], repository_root=ROOT)
    require(profile.experiment_id == experiment_id, "experiment_registry_binding")
    return Experiment(profile, methods[reference["method"]])


def compose_experiment(experiment_id):
    """Select a registered experiment for offline composition, not authorization."""
    return _compose(experiment_id, load_experiment_registry())


def historical_experiment():
    """Compatibility entry point for the retired, reviewed historical pilot."""
    registry = load_experiment_registry()
    experiment = _compose(registry["historical_experiment"], registry)
    require(type(experiment.profile) is ExperimentProfile, "experiment_registry_historical")
    return experiment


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
