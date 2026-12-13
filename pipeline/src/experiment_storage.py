"""Read-only inventory verification and export of reviewed, public experiment data.

Persistence is not execution authorization. Callers must validate the scientific
and publication contracts before exporting; this module never runs experiments.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil

from data_paths import read_experiment_manifest, resolve_data_path, _without_symlinks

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
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                      parse_constant=_invalid_constant)


def stored_json(value):
    """Version 1: sorted keys, two-space indentation, UTF-8, final LF."""
    raw = (json.dumps(value, ensure_ascii=False, sort_keys=True,
                      indent=2, allow_nan=False) + "\n").encode("utf-8")
    if parse_json(raw) != value:
        raise ValueError("non_json_value")
    return raw


def object_sha256(value):
    """Version 1 canonical object digest, distinct from storage/live wire pins."""
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _hashes(raw):
    return {"size_bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
            "git_blob_sha256": hashlib.sha256(
                b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()}


def _artifact_name(value):
    if not isinstance(value, str):
        raise ValueError("invalid_artifact_path")
    path = PurePosixPath(value)
    if (str(path) != value or not path.parts or path.suffix != ".json"
            or path.name == "manifest.json"
            or not NAME.fullmatch(path.stem)
            or any(not NAME.fullmatch(part) for part in path.parts[:-1])):
        raise ValueError("invalid_artifact_path")
    return value


def verify_experiment(root, manifest_path):
    """Check stored files against local pins. Source hashes are provenance."""
    root = Path(root).resolve()
    doc = read_experiment_manifest(root, manifest_path)
    owner = root / PurePosixPath(manifest_path).parent
    records = doc["artifacts"]
    seen = set()
    for row in records:
        path = row["path"]
        if path in seen:
            raise ValueError("duplicate_artifact")
        seen.add(path)
        file = resolve_data_path(root, path, index={path: path})
        with file.open("rb") as stream:
            raw = stream.read(MAX_ARTIFACT_BYTES + 1)
        if not 0 < len(raw) <= MAX_ARTIFACT_BYTES:
            raise ValueError("artifact_size")
        hashes = _hashes(raw)
        if row.get("git_blob_sha256") != hashes["git_blob_sha256"]:
            raise ValueError("artifact_blob_mismatch")
        for key in ("size_bytes", "sha256"):
            if key in row and row[key] != hashes[key]:
                raise ValueError("artifact_digest_mismatch")
        value = parse_json(raw)
        if "object_sha256" in row and row["object_sha256"] != object_sha256(value):
            raise ValueError("artifact_object_mismatch")
    entries = list(owner.rglob("*"))
    if any(entry.is_symlink() for entry in entries):
        raise ValueError("unsafe_data_path")
    actual = {entry.relative_to(root).as_posix() for entry in entries if entry.is_file()}
    if actual != seen | {manifest_path}:
        raise ValueError("unregistered_artifact")
    return doc


def export_experiment(root, study_id, experiment_id, artifacts, *, provenance):
    """Export a new immutable inventory from explicitly reviewed JSON artifacts.

    Artifacts map relative JSON paths to (role, object or pinned JSON bytes).
    Frozen input bytes remain untouched. No overwrite, active-journal operation,
    root manifest mutation or authorization. The manifest is written last.
    """
    for name in (study_id, experiment_id):
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError("invalid_domain_id")
    if not isinstance(artifacts, dict) or not artifacts:
        raise ValueError("missing_artifacts")
    if not isinstance(provenance, dict) or not provenance:
        raise ValueError("missing_provenance")
    root = Path(root).resolve()
    owner = f"data/studies/{study_id}/experiments/{experiment_id}"
    target = _without_symlinks(root, owner)
    if target.exists():
        raise FileExistsError(owner)
    rows, payloads = [], {}
    for name, (role, value) in sorted(artifacts.items()):
        _artifact_name(name)
        if not isinstance(role, str) or not NAME.fullmatch(role):
            raise ValueError("invalid_artifact_role")
        raw = value if isinstance(value, bytes) else stored_json(value)
        if not 0 < len(raw) <= MAX_ARTIFACT_BYTES:
            raise ValueError("artifact_size")
        parsed = parse_json(raw)
        path = f"{owner}/{name}"
        rows.append({"path": path, "role": role, **_hashes(raw),
                     "object_sha256": object_sha256(parsed)})
        payloads[name] = raw
    doc = {"schema": SCHEMA, "version": VERSION, "artifacts": rows,
           "provenance": provenance}
    manifest = stored_json(doc)
    target.mkdir(parents=True, exist_ok=False)
    try:
        for name, raw in payloads.items():
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as stream:
                stream.write(raw)
        with (target / "manifest.json").open("xb") as stream:
            stream.write(manifest)
        return verify_experiment(root, owner + "/manifest.json")
    except Exception:
        # Only the directory created exclusively by this call is removed.
        shutil.rmtree(target)
        raise
