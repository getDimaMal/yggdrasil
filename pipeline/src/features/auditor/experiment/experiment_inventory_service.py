"""
Experiment-owned registered paths, finalization and read-only verification.

Persistence is not execution authorization. Callers must validate the scientific
and publication contracts before finalizing; this module never runs experiments.
"""

import json
import re
from pathlib import PurePosixPath

from core.files import FileService

SCHEMA = "experiment-inventory"
VERSION = 1
MAX_MANIFEST_BYTES = 2_000_000
MAX_ARTIFACT_BYTES = 20 * 1024 * 1024
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _data_path(value):
    value = FileService.validate_path(value)
    if not value.startswith("data/") or value == "data/manifest.json":
        raise ValueError("unsafe_data_path")
    return value


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_manifest_key")
        result[key] = value
    return result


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
    def __init__(self, files: FileService):
        self._files = files

    def _read_artifact(self, path):
        return self._files.read_bytes(path, maximum=MAX_ARTIFACT_BYTES, size_error="artifact_size")

    def _check_files(self, owner, expected):
        if self._files.list_files(owner) != expected:
            raise ValueError("unregistered_artifact")

    @staticmethod
    def build_path_index(records):
        """Derive one index from the owning records, including historical aliases."""
        index = {}
        if not isinstance(records, (list, tuple)):
            raise ValueError("invalid_data_index")
        for row in records:
            current = _data_path(row["path"])
            previous = row.get("previous_paths", [])
            if not isinstance(previous, list):
                raise ValueError("invalid_data_index")
            aliases = [_data_path(p) for p in previous]
            if "original_path" in row:
                aliases.append(FileService.validate_path(row["original_path"]))
            for name in [current, *aliases]:
                if name in index or name.endswith("/manifest.json"):
                    raise ValueError("ambiguous_data_path")
                index[name] = current
        return index

    def read_manifest(self, path):
        raw = self._files.read_bytes(
            path, maximum=MAX_MANIFEST_BYTES, size_error="invalid_data_index"
        )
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
        doc = self.read_manifest(path)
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
        for study in self._files.list_directories("data/studies"):
            for experiment in self._files.list_directories(f"{study}/experiments"):
                path = f"{experiment}/manifest.json"
                if self._files.resolve_path(path).exists():
                    yield path, self.read_experiment_manifest(path)

    def load_inventory(self):
        """Return the discovered experiment-owned inventories."""
        return dict(self.discover_experiment_manifests())

    def load_path_index(self):
        return self.build_path_index(
            [row for doc in self.load_inventory().values() for row in doc["artifacts"]]
        )

    def resolve_path(self, value, *, index=None):
        """Resolve registered paths; callers still verify independently pinned bytes."""
        value = FileService.validate_path(value)
        if index is None:
            index = self.load_path_index()
        if value not in index:
            raise ValueError("unknown_data_path")
        current = _data_path(index[value])
        if value != current and self._files.resolve_path(value).exists():
            raise ValueError("ambiguous_data_path")
        return self._files.resolve_path(current)

    def verify_inventory(self, manifest_path):
        """Check stored files against local pins. Source hashes are provenance."""
        doc = self.read_experiment_manifest(manifest_path)
        owner = PurePosixPath(manifest_path).parent.as_posix()
        records = doc["artifacts"]
        seen = set()
        for row in records:
            path = row["path"]
            if path in seen:
                raise ValueError("duplicate_artifact")
            seen.add(path)
            raw = self._read_artifact(path)
            hashes = FileService.artifact_hashes(raw)
            if row.get("git_blob_sha256") != hashes["git_blob_sha256"]:
                raise ValueError("artifact_blob_mismatch")
            for key in ("size_bytes", "sha256"):
                if key in row and row[key] != hashes[key]:
                    raise ValueError("artifact_digest_mismatch")
            value = FileService.parse_json(raw)
            if "object_sha256" in row and row["object_sha256"] != FileService.object_sha256(value):
                raise ValueError("artifact_object_mismatch")
        self._check_files(owner, seen | {manifest_path})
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
        target = self._files.resolve_path(owner)
        if not target.is_dir():
            raise ValueError("missing_experiment_directory")
        manifest_path = owner + "/manifest.json"
        manifest_file = self._files.resolve_path(manifest_path)
        if manifest_file.exists():
            raise FileExistsError(manifest_path)
        rows = []
        for name, (role, expected_sha256) in sorted(artifacts.items()):
            path = f"{owner}/{name}"
            raw = self._read_artifact(path)
            hashes = FileService.artifact_hashes(raw)
            if hashes["sha256"] != expected_sha256:
                raise ValueError("artifact_reviewed_digest_mismatch")
            parsed = FileService.parse_json(raw)
            rows.append(
                {
                    "path": path,
                    "role": role,
                    **hashes,
                    "object_sha256": FileService.object_sha256(parsed),
                }
            )
        self._check_files(owner, {row["path"] for row in rows})
        doc = {"schema": SCHEMA, "version": VERSION, "artifacts": rows, "provenance": provenance}
        manifest = FileService.encode_stored_json(doc)
        # Exclusive creation; rollback only the newly created manifest.
        with self._files.create_bytes(manifest_path, manifest):
            return self.verify_inventory(manifest_path)
