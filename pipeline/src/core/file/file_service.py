"""Repository-independent file access and byte-preserving serialization."""

import hashlib
import json
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError("invalid_json_number")


class FileService:
    """Resolve and access canonical relative paths under one explicit root."""

    def __init__(self, root):
        self._root = Path(root).resolve()

    @staticmethod
    def parse_json(raw, *, parse_float=float):
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique,
            parse_constant=_invalid_constant,
            parse_float=parse_float,
        )

    @staticmethod
    def encode_stored_json(value):
        """Version 1: sorted keys, two-space indentation, UTF-8, final LF."""
        raw = (
            json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
        ).encode("utf-8")
        if FileService.parse_json(raw) != value:
            raise ValueError("non_json_value")
        return raw

    @staticmethod
    def object_sha256(value):
        """Version 1 canonical object digest, distinct from storage/live wire pins."""
        return hashlib.sha256(
            json.dumps(
                value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
        ).hexdigest()

    @staticmethod
    def artifact_hashes(raw):
        return {
            "size_bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "git_blob_sha256": hashlib.sha256(
                b"blob " + str(len(raw)).encode() + b"\0" + raw
            ).hexdigest(),
        }

    @staticmethod
    def validate_path(value):
        if (
            not isinstance(value, str)
            or not value
            or "\\" in value
            or any(ord(char) < 32 for char in value)
        ):
            raise ValueError("unsafe_data_path")
        path = PurePosixPath(value)
        if (
            path.is_absolute()
            or ":" in value
            or ".." in path.parts
            or str(path) != value
            or value == "."
        ):
            raise ValueError("unsafe_data_path")
        return value

    def resolve_path(self, value):
        path = self._root
        for part in PurePosixPath(self.validate_path(value)).parts:
            path = path / part
            if path.is_symlink():
                raise ValueError("unsafe_data_path")
        return path

    def list_directories(self, value):
        directory = self.resolve_path(value)
        if not directory.exists():
            return ()
        if not directory.is_dir():
            raise ValueError("unsafe_data_path")
        entries = sorted(directory.iterdir())
        if any(entry.is_symlink() for entry in entries):
            raise ValueError("unsafe_data_path")
        return tuple(
            entry.relative_to(self._root).as_posix() for entry in entries if entry.is_dir()
        )

    def list_files(self, value):
        entries = list(self.resolve_path(value).rglob("*"))
        if any(entry.is_symlink() for entry in entries):
            raise ValueError("unsafe_data_path")
        return {entry.relative_to(self._root).as_posix() for entry in entries if entry.is_file()}

    def read_bytes(self, value, *, maximum=None, size_error="file_size"):
        path = self.resolve_path(value)
        if maximum is None:
            return path.read_bytes()
        with path.open("rb") as stream:
            raw = stream.read(maximum + 1)
        if not 0 < len(raw) <= maximum:
            raise ValueError(size_error)
        return raw

    @contextmanager
    def create_bytes(self, value, raw):
        """Create exclusively and roll back this file if writing or caller validation fails."""
        path = self.resolve_path(value)
        stream = path.open("xb")
        try:
            with stream:
                stream.write(raw)
            yield path
        except Exception:
            path.unlink()
            raise

    @contextmanager
    def open_read(self, value):
        """Read a regular, root-relative file as a binary stream."""
        path = self.resolve_path(value)
        if not stat.S_ISREG(path.stat().st_mode):
            raise ValueError("unsafe_data_path")
        with path.open("rb") as stream:
            yield stream

    @contextmanager
    def create_stream(self, value):
        """Stage bytes in the owning directory and publish exclusively on success."""
        path = self.resolve_path(value)
        if path.exists():
            raise FileExistsError(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path = self.resolve_path(value)
        temporary = tempfile.NamedTemporaryFile(mode="wb", dir=path.parent, delete=False)
        staged = Path(temporary.name)
        try:
            with temporary:
                yield temporary
            path = self.resolve_path(value)
            os.link(staged, path)
        finally:
            staged.unlink()
