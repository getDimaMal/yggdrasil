"""Compatibility exports for the relocated data registry."""

from features.data_registry import (
    MANIFEST,
    MAX_MANIFEST_BYTES,
    experiment_manifests,
    load_inventory,
    path_index,
    read_experiment_manifest,
    read_manifest,
    resolve_data_path,
)

__all__ = [
    "MANIFEST",
    "MAX_MANIFEST_BYTES",
    "experiment_manifests",
    "load_inventory",
    "path_index",
    "read_experiment_manifest",
    "read_manifest",
    "resolve_data_path",
]
