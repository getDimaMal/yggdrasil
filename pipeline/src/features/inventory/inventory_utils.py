"""Shared inventory serialization, digests and filesystem path checks."""

import hashlib
import json
from pathlib import PurePosixPath


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError("invalid_json_number")


def parse_json(raw):
    return json.loads(
        raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid_constant
    )


def encode_stored_json(value):
    """Version 1: sorted keys, two-space indentation, UTF-8, final LF."""
    raw = (
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")
    if parse_json(raw) != value:
        raise ValueError("non_json_value")
    return raw


def object_sha256(value):
    """Version 1 canonical object digest, distinct from storage/live wire pins."""
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    ).hexdigest()


def artifact_hashes(raw):
    return {
        "size_bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "git_blob_sha256": hashlib.sha256(
            b"blob " + str(len(raw)).encode() + b"\0" + raw
        ).hexdigest(),
    }


def without_symlinks(root, path):
    result = root
    for part in PurePosixPath(path).parts:
        result = result / part
        if result.is_symlink():
            raise ValueError("unsafe_data_path")
    return result
