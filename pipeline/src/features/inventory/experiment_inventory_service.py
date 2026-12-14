"""
In-place finalization and read-only verification of public experiment data.

Persistence is not execution authorization. Callers must validate the scientific
and publication contracts before finalizing; this module never runs experiments.
"""

import hashlib
import json
import re
from pathlib import PurePosixPath

from .data_inventory_service import DataInventoryService, _without_symlinks

SCHEMA = "experiment-inventory"
VERSION = 1
MAX_ARTIFACT_BYTES = 20 * 1024 * 1024
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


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


def _hashes(raw):
    return {
        "size_bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "git_blob_sha256": hashlib.sha256(
            b"blob " + str(len(raw)).encode() + b"\0" + raw
        ).hexdigest(),
    }


def _artifact_name(value):
    if not isinstance(value, str):
        raise ValueError("invalid_artifact_path")
    path = PurePosixPath(value)
    if (
        str(path) != value
        or not path.parts
        or path.suffix != ".json"
        or path.name == "manifest.json"
        or not NAME.fullmatch(path.stem)
        or any(not NAME.fullmatch(part) for part in path.parts[:-1])
    ):
        raise ValueError("invalid_artifact_path")
    return value


def _read_artifact(file):
    with file.open("rb") as stream:
        raw = stream.read(MAX_ARTIFACT_BYTES + 1)
    if not 0 < len(raw) <= MAX_ARTIFACT_BYTES:
        raise ValueError("artifact_size")
    return raw


def _check_files(root, owner, expected):
    entries = list(owner.rglob("*"))
    if any(entry.is_symlink() for entry in entries):
        raise ValueError("unsafe_data_path")
    actual = {entry.relative_to(root).as_posix() for entry in entries if entry.is_file()}
    if actual != expected:
        raise ValueError("unregistered_artifact")


def _owner(study_id, experiment_id):
    for name in (study_id, experiment_id):
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError("invalid_domain_id")
    return f"data/studies/{study_id}/experiments/{experiment_id}"


def _check_artifacts(artifacts, provenance):
    if not isinstance(artifacts, dict) or not artifacts:
        raise ValueError("missing_artifacts")
    if not isinstance(provenance, dict) or not provenance:
        raise ValueError("missing_provenance")
    for name, (role, _) in artifacts.items():
        _artifact_name(name)
        if not isinstance(role, str) or not NAME.fullmatch(role):
            raise ValueError("invalid_artifact_role")


class ExperimentInventoryService:
    def __init__(self, data_inventory: DataInventoryService):
        self._data_inventory = data_inventory

    def verify_inventory(self, manifest_path):
        """Check stored files against local pins. Source hashes are provenance."""
        root = self._data_inventory.root.resolve()
        doc = self._data_inventory.read_experiment_manifest(manifest_path)
        owner = root / PurePosixPath(manifest_path).parent
        records = doc["artifacts"]
        seen = set()
        for row in records:
            path = row["path"]
            if path in seen:
                raise ValueError("duplicate_artifact")
            seen.add(path)
            file = self._data_inventory.resolve_path(path, index={path: path})
            raw = _read_artifact(file)
            hashes = _hashes(raw)
            if row.get("git_blob_sha256") != hashes["git_blob_sha256"]:
                raise ValueError("artifact_blob_mismatch")
            for key in ("size_bytes", "sha256"):
                if key in row and row[key] != hashes[key]:
                    raise ValueError("artifact_digest_mismatch")
            value = parse_json(raw)
            if "object_sha256" in row and row["object_sha256"] != object_sha256(value):
                raise ValueError("artifact_object_mismatch")
        _check_files(root, owner, seen | {manifest_path})
        return doc

    def finalize_inventory(self, study_id, experiment_id, artifacts, *, provenance):
        """
        Register reviewed existing JSON files in place, without rewriting them.

        Artifacts map relative paths to (role, independently reviewed raw SHA-256).
        The caller must complete execution and scientific/publication validation
        first. The finalized manifest is created once; no Git or journal writes.
        """
        owner = _owner(study_id, experiment_id)
        _check_artifacts(artifacts, provenance)
        root = self._data_inventory.root.resolve()
        target = _without_symlinks(root, owner)
        if not target.is_dir():
            raise ValueError("missing_experiment_directory")
        manifest_path = owner + "/manifest.json"
        manifest_file = _without_symlinks(root, manifest_path)
        if manifest_file.exists():
            raise FileExistsError(manifest_path)
        rows = []
        for name, (role, expected_sha256) in sorted(artifacts.items()):
            path = f"{owner}/{name}"
            raw = _read_artifact(_without_symlinks(root, path))
            hashes = _hashes(raw)
            if hashes["sha256"] != expected_sha256:
                raise ValueError("artifact_reviewed_digest_mismatch")
            parsed = parse_json(raw)
            rows.append(
                {"path": path, "role": role, **hashes, "object_sha256": object_sha256(parsed)}
            )
        _check_files(root, target, {row["path"] for row in rows})
        doc = {"schema": SCHEMA, "version": VERSION, "artifacts": rows, "provenance": provenance}
        manifest = encode_stored_json(doc)
        # Exclusive creation; never remove a pre-existing manifest or input.
        stream = manifest_file.open("xb")
        try:
            with stream:
                stream.write(manifest)
            return self.verify_inventory(manifest_path)
        except Exception:
            manifest_file.unlink()
            raise
