"""Compatibility exports for the relocated data registry."""

from features.data_registry import (
    MANIFEST,
    MAX_MANIFEST_BYTES,
    build_path_index,
    discover_experiment_manifests,
    load_data_inventory,
    read_experiment_manifest,
    read_manifest,
    resolve_data_path,
)

experiment_manifests = discover_experiment_manifests
load_inventory = load_data_inventory
path_index = build_path_index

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
