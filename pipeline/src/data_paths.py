"""Resolve registered data locations without changing historical identities."""
import json
from pathlib import Path, PurePosixPath


MANIFEST = "data/manifest.json"
MAX_MANIFEST_BYTES = 2_000_000


def _safe_path(value):
    if (not isinstance(value, str) or not value or "\\" in value
            or any(ord(char) < 32 for char in value)):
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


def path_index(manifest):
    """Derive one index from the owning records, including historical aliases."""
    index = {}
    for section in ("generated", "evidence_objects", "research_objects"):
        rows = manifest[section]
        if not isinstance(rows, list):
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
                if name in index or name == MANIFEST:
                    raise ValueError("ambiguous_data_path")
                index[name] = current
    return index


def _without_symlinks(root, path):
    result = root
    for part in PurePosixPath(path).parts:
        result = result / part
        if result.is_symlink():
            raise ValueError("unsafe_data_path")
    return result


def resolve_data_path(root, value, *, index=None):
    """Resolve an exact path; callers still verify independently pinned bytes.

    Isolated checkouts without a manifest may use explicit data paths.
    A present manifest is authoritative and unknown paths are rejected.
    """
    root = Path(root).resolve()
    value = _safe_path(value)
    manifest_path = _without_symlinks(root, MANIFEST)
    if index is None and manifest_path.exists():
        with manifest_path.open("rb") as stream:
            raw = stream.read(MAX_MANIFEST_BYTES + 1)
        if not 0 < len(raw) <= MAX_MANIFEST_BYTES:
            raise ValueError("invalid_data_index")
        index = path_index(json.loads(raw, object_pairs_hook=_unique_object))
    if index is None:
        return _without_symlinks(root, _data_path(value))
    if value not in index:
        raise ValueError("unknown_data_path")
    current = _data_path(index[value])
    if value != current and _without_symlinks(root, value).exists():
        raise ValueError("ambiguous_data_path")
    return _without_symlinks(root, current)
