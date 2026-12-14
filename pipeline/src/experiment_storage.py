"""Compatibility exports for the relocated experiment storage."""

from features.data_registry import (
    MAX_ARTIFACT_BYTES,
    SCHEMA,
    VERSION,
    encode_stored_json,
    finalize_experiment_inventory,
    object_sha256,
    parse_json,
    verify_experiment_inventory,
)

finalize_experiment = finalize_experiment_inventory
stored_json = encode_stored_json
verify_experiment = verify_experiment_inventory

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
