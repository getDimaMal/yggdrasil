"""Explicit registered-profile reconstruction and local fake-transport rehearsal."""

import argparse
import json
from pathlib import Path

from auditor.auditor_utils import digest, encode, require
from features.inventory import DataInventoryService, ExperimentInventoryService

ROOT = Path(__file__).resolve().parents[4]


def registered_profile(root, experiment_id):
    """Select one owning inventory by its directory ID, never by an arbitrary path."""
    inventory = DataInventoryService(root)
    _, local = inventory.load_inventory()
    matches = [(path, doc) for path, doc in local.items() if path.split("/")[-2] == experiment_id]
    require(len(matches) == 1, "registered_experiment_id")
    path, _ = matches[0]
    doc = ExperimentInventoryService(inventory).verify_inventory(path)
    profiles = [row for row in doc["artifacts"] if row["role"] == "profile"]
    require(len(profiles) == 1, "registered_experiment_profile")
    return path, profiles[0]


def verify_profile(experiment_id, *, root=ROOT):
    """Reconstruct exact request hashes and exercise isolated publication."""
    root = Path(root).resolve()
    manifest_path, row = registered_profile(root, experiment_id)
    before = (root / manifest_path).read_bytes()
    from auditor import compose_experiment
    from auditor.experiment import LearningCommonsAdapter
    from auditor.experiment.experiment_planning import experiment_plan
    from auditor.protocols import academic_alignment
    from auditor.tests.fixtures import DEPLOYMENT
    from auditor.tests.rehearsal import verify_profile_rehearsal

    experiment = compose_experiment(
        profile_path=row["path"],
        expected_blob=row["git_blob_sha256"],
        repository_root=root,
        method=academic_alignment,
    )
    source = LearningCommonsAdapter()
    report, prepared = experiment.reconstruct(source.stream_source, source.verify_node)
    plan = experiment_plan(
        prepared,
        experiment=experiment,
        activation_id="offline-check",
        approval_ref="not-authorized",
        revision="0" * 64,
        expires_at="2000-01-01T00:00:00+00:00",
        rights_ref="not-authorized",
    )
    rehearsal = verify_profile_rehearsal(experiment, prepared, deployment=DEPLOYMENT)
    ExperimentInventoryService(DataInventoryService(root)).verify_inventory(manifest_path)
    require((root / manifest_path).read_bytes() == before, "registered_experiment_mutated")
    return {
        "experiment_id": experiment_id,
        "profile_id": experiment.profile.experiment_id,
        "offline_rehearsal": rehearsal,
        "verified_descriptors": report["descriptor_count"],
        "request_hashes_verified": len(prepared),
        "reserved_tokens": experiment.profile.policy.reserved_tokens,
        "candidate_plan_sha256": digest(encode(plan)),
        "provider_calls": 0,
        "production_journal_writes": 0,
        "canonical_changes": 0,
        "execution_authorized": False,
        "registered_evidence_unchanged": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment-id", required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(verify_profile(args.experiment_id), sort_keys=True))
    except Exception:
        raise SystemExit("profile_reconstruction_failed") from None
