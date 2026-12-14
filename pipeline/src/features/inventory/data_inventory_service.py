"""Resolve registered data locations without changing historical identities."""

import json
from pathlib import Path, PurePosixPath

MANIFEST = "data/manifest.json"
MAX_MANIFEST_BYTES = 2_000_000


def _safe_path(value):
    if (
        not isinstance(value, str)
        or not value
        or "\\" in value
        or any(ord(char) < 32 for char in value)
    ):
        raise ValueError("unsafe_data_path")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or str(path) != value or value == ".":
        raise ValueError("unsafe_data_path")
    return value


def _data_path(value):
    value = _safe_path(value)
    if not value.startswith("data/") or value == MANIFEST:
        raise ValueError("unsafe_data_path")
    return value


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_manifest_key")
        result[key] = value
    return result


def _without_symlinks(root, path):
    result = root
    for part in PurePosixPath(path).parts:
        result = result / part
        if result.is_symlink():
            raise ValueError("unsafe_data_path")
    return result


def _directories(parent):
    if not parent.exists():
        return ()
    if not parent.is_dir():
        raise ValueError("unsafe_data_path")
    entries = sorted(parent.iterdir())
    if any(entry.is_symlink() for entry in entries):
        raise ValueError("unsafe_data_path")
    return [entry for entry in entries if entry.is_dir()]


class DataInventoryService:
    def __init__(self, root):
        self._root = Path(root)

    @property
    def root(self):
        return self._root

    @staticmethod
    def build_path_index(manifest, experiment_records=()):
        """Derive one index from the owning records, including historical aliases."""
        index = {}
        for rows in (manifest["generated"], manifest["evidence_objects"], experiment_records):
            if not isinstance(rows, (list, tuple)):
                raise ValueError("invalid_data_index")
            for row in rows:
                current = _data_path(row["path"])
                previous = row.get("previous_paths", [])
                if not isinstance(previous, list):
                    raise ValueError("invalid_data_index")
                aliases = [_data_path(p) for p in previous]
                if "original_path" in row:
                    aliases.append(_safe_path(row["original_path"]))
                for name in [current, *aliases]:
                    if name in index or name == MANIFEST or name.endswith("/manifest.json"):
                        raise ValueError("ambiguous_data_path")
                    index[name] = current
        return index

    @staticmethod
    def read_manifest(path):
        with path.open("rb") as stream:
            raw = stream.read(MAX_MANIFEST_BYTES + 1)
        if not 0 < len(raw) <= MAX_MANIFEST_BYTES:
            raise ValueError("invalid_data_index")
        return json.loads(raw, object_pairs_hook=_unique_object)

    def read_experiment_manifest(self, path):
        """Read an experiment-owned inventory; records cannot escape its domain."""
        path = _data_path(path)
        parts = PurePosixPath(path).parts
        if (
            len(parts) != 6
            or parts[1] != "studies"
            or parts[3] != "experiments"
            or parts[-1] != "manifest.json"
        ):
            raise ValueError("invalid_experiment_manifest")
        doc = self.read_manifest(_without_symlinks(self._root, path))
        if (
            not isinstance(doc, dict)
            or not {"schema", "version", "artifacts"} <= doc.keys()
            or set(doc) - {"schema", "version", "artifacts", "provenance"}
            or doc["schema"] != "experiment-inventory"
            or type(doc["version"]) is not int
            or doc["version"] != 1
            or not isinstance(doc["artifacts"], list)
            or not doc["artifacts"]
        ):
            raise ValueError("invalid_experiment_manifest")
        owner = "/".join(parts[:-1]) + "/"
        for row in doc["artifacts"]:
            if (
                not isinstance(row, dict)
                or not _data_path(row["path"]).startswith(owner)
                or row["path"].endswith("/manifest.json")
            ):
                raise ValueError("invalid_experiment_owner")
        return doc

    def discover_experiment_manifests(self):
        """Discover local inventories without maintaining a parallel root catalog."""
        root = self._root.resolve()
        studies = _without_symlinks(root, "data/studies")
        for study in _directories(studies):
            experiments = _without_symlinks(
                root, (study / "experiments").relative_to(root).as_posix()
            )
            for experiment in _directories(experiments):
                path = (experiment / "manifest.json").relative_to(root).as_posix()
                manifest = _without_symlinks(root, path)
                if manifest.exists():
                    yield path, self.read_experiment_manifest(path)

    def load_inventory(self):
        """Return root release records and local experiment records, without I/O to Git."""
        root = self._root.resolve()
        path = _without_symlinks(root, MANIFEST)
        release = self.read_manifest(path) if path.exists() else None
        local = dict(self.discover_experiment_manifests())
        return release, local

    def resolve_path(self, value, *, index=None):
        """
        Resolve an exact path; callers still verify independently pinned bytes.

        Isolated checkouts without a manifest may use explicit data paths.
        Present inventories are authoritative and unknown paths are rejected.
        """
        root = self._root.resolve()
        value = _safe_path(value)
        if index is None:
            release, local = self.load_inventory()
            if release is not None or local:
                index = self.build_path_index(
                    release or {"generated": [], "evidence_objects": []},
                    [row for doc in local.values() for row in doc["artifacts"]],
                )
        if index is None:
            return _without_symlinks(root, _data_path(value))
        if value not in index:
            raise ValueError("unknown_data_path")
        current = _data_path(index[value])
        if value != current and _without_symlinks(root, value).exists():
            raise ValueError("ambiguous_data_path")
        return _without_symlinks(root, current)
