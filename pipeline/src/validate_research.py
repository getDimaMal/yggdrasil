"""Verify the independently pinned historical research in the release snapshot."""
import json
from pathlib import Path
from auditor import compose_experiment, verify_research
from auditor.models.integrity import require
from auditor.protocols import academic_alignment

ROOT = Path(__file__).parents[2]
PROFILE_PATH = "data/reviews/manifests/wa-va-math-multi-agent-v1-profile.json"
PROFILE_BLOB = "ba5ae7e57550db797f6c527785afacdb0d7ce3642f09008f4268e79ecb12fb17"


def historical_storage():
    """Read the exact archived journal configuration for verification only."""
    from auditor.config.loaders import load_storage_configuration
    return load_storage_configuration(ROOT / "pipeline/src/auditor/config/storage.json",
        expected_sha256="4b1c0b25c5fe96b1d8b241ca963b855477e52fcf38d28044218378a6101535d5")


def historical_experiment():
    """Explicit historical verification target; not a default live experiment."""
    experiment = compose_experiment(profile_path=PROFILE_PATH, expected_blob=PROFILE_BLOB,
                                    repository_root=ROOT, method=academic_alignment)
    require(experiment.profile.historical is not None, "historical_evidence_required")
    return experiment


def main():
    from validate_manifest import MANIFEST
    from review import task_id
    manifest = json.loads((ROOT / MANIFEST).read_bytes())
    return verify_research(experiment=historical_experiment(), manifest=manifest, task_id=task_id)


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True))
