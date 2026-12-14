"""Compatibility functions for the relocated experiment inventory service."""

from features.inventory import (
    MAX_ARTIFACT_BYTES,
    SCHEMA,
    VERSION,
    DataInventoryService,
    ExperimentInventoryService,
    encode_stored_json,
    object_sha256,
    parse_json,
)

stored_json = encode_stored_json


def finalize_experiment(root, study_id, experiment_id, artifacts, *, provenance):
    return ExperimentInventoryService(DataInventoryService(root)).finalize_inventory(
        study_id, experiment_id, artifacts, provenance=provenance
    )


def verify_experiment(root, manifest_path):
    return ExperimentInventoryService(DataInventoryService(root)).verify_inventory(manifest_path)


__all__ = [
    "MAX_ARTIFACT_BYTES",
    "SCHEMA",
    "VERSION",
    "finalize_experiment",
    "object_sha256",
    "parse_json",
    "stored_json",
    "verify_experiment",
]
