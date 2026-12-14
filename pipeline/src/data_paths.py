"""Compatibility functions for the relocated inventory services."""

from features.inventory import MANIFEST, MAX_MANIFEST_BYTES, DataInventoryService

path_index = DataInventoryService.build_path_index
read_manifest = DataInventoryService.read_manifest


def experiment_manifests(root):
    return DataInventoryService(root).discover_experiment_manifests()


def load_inventory(root):
    return DataInventoryService(root).load_inventory()


def read_experiment_manifest(root, path):
    return DataInventoryService(root).read_experiment_manifest(path)


def resolve_data_path(root, value, *, index=None):
    return DataInventoryService(root).resolve_path(value, index=index)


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
