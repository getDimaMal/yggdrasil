"""Scientific protocol execution and evidence verification."""
from auditor.controllers.composition import compose_experiment
from auditor.services.research import verify_research

__all__ = ["compose_experiment", "verify_research"]
