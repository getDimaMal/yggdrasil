"""Explicit historical composition; no implicit selection inside application services."""
from auditor.config.loaders import load_wa_va_profile
from auditor.protocols import wa_va_multi_agent_v1
from auditor.services.experiment import Experiment
from auditor.services.owner import pilot_store as configured_store
from auditor.services.research import verify_research as verify_evidence


def historical_experiment():
    return Experiment(load_wa_va_profile(), wa_va_multi_agent_v1)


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
