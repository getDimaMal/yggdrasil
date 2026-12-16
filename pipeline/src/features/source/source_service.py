"""Acquire exact registered originals and read pinned records without normalization."""

import hashlib
import time
from contextlib import contextmanager
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

from core.data_contract import SourceVersion
from core.file import FileService

from .readers.jsonl_v1 import JsonlV1
from .source_models import SourceRead
from .source_registry_service import SourceRegistryService

MAX_BYTES = 512 * 1024 * 1024
MAX_LINE = 2 * 1024 * 1024
CHUNK_SIZE = 64 * 1024
TIMEOUT = 60
_READERS = {"jsonl_v1.py": JsonlV1}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SourceService:
    def __init__(
        self,
        files: FileService,
        *,
        authorize=None,
        open_source=None,
        max_bytes=MAX_BYTES,
        max_line=MAX_LINE,
        timeout=TIMEOUT,
    ):
        if not all(type(value) is int and value > 0 for value in (max_bytes, max_line, timeout)):
            raise ValueError("invalid_source_limits")
        self._files = files
        self._registry = SourceRegistryService(files)
        self._authorize = authorize
        self._open_source = open_source
        self._max_bytes = max_bytes
        self._max_line = max_line
        self._timeout = timeout

    @property
    def versions(self):
        return self._registry.versions

    @property
    def relationships(self):
        return self._registry.relationships

    def get_version(self, version_id: UUID) -> SourceVersion:
        return self._registry.get_version(version_id)

    def select_version(self, source_key: str, release: str) -> SourceVersion:
        return self._registry.select_version(source_key, release)

    def resolve_version_path(self, source_key: str, release: str):
        return self._registry.resolve_version_path(source_key, release)

    def _raw_path(self, version, file):
        directory = self._registry.version_directory(version.source_key, version.version)
        path = f"{directory}/raw/{file.path}"
        self._files.resolve_path(path)
        return path

    def _require_permission(self, action, version, file):
        if (
            version.rights.license is None
            or version.rights.attribution is None
            or self._authorize is None
            or self._authorize(action, version, file) is not True
        ):
            raise ValueError("source_rights_not_authorized")

    def _verify_stream(self, stream, expected_sha256, *, target=None, deadline=None):
        digest = hashlib.sha256()
        size = 0
        while True:
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError("source_download_timeout")
            chunk = stream.read1(min(CHUNK_SIZE, self._max_bytes - size + 1))
            if not chunk:
                break
            size += len(chunk)
            if size > self._max_bytes:
                raise ValueError("source_file_size")
            digest.update(chunk)
            if target is not None:
                target.write(chunk)
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("source_download_timeout")
        if not size:
            raise ValueError("empty_source_file")
        if digest.hexdigest() != expected_sha256:
            raise ValueError("source_digest_mismatch")
        return size

    @contextmanager
    def _response(self, url):
        request = Request(
            url, headers={"User-Agent": "Yggdrasil-source", "Accept-Encoding": "identity"}
        )
        open_source = self._open_source or build_opener(_NoRedirect()).open
        try:
            response = open_source(request, timeout=self._timeout)
        except HTTPError as error:
            error.close()
            if 300 <= error.code < 400:
                raise ValueError("unexpected_source_redirect") from error
            raise
        with response:
            if response.geturl() != url or 300 <= response.status < 400:
                raise ValueError("unexpected_source_redirect")
            if (
                response.status != 200
                or response.headers.get("Content-Encoding", "identity") != "identity"
            ):
                raise ValueError("invalid_source_response")
            yield response

    def _download(self, file, path):
        deadline = time.monotonic() + self._timeout
        with self._response(file.url) as response:
            length = response.headers.get("Content-Length")
            if length is not None and (
                not length.isascii()
                or not length.isdecimal()
                or not 0 < int(length) <= self._max_bytes
            ):
                raise ValueError("source_file_size")
            with self._files.create_stream(path) as target:
                size = self._verify_stream(response, file.sha256, target=target, deadline=deadline)
                if length is not None and int(length) != size:
                    raise ValueError("source_content_length_mismatch")

    def acquire(self, source_key: str, release: str) -> SourceVersion:
        version = self._registry.select_version(source_key, release)
        if not version.files:
            raise ValueError("missing_source_files")
        paths = []
        for file in version.files:
            self._require_permission("acquire", version, file)
            paths.append(self._raw_path(version, file))
        missing = []
        for file, path in zip(version.files, paths, strict=True):
            try:
                with self._files.open_read(path) as stream:
                    self._verify_stream(stream, file.sha256)
            except FileNotFoundError:
                missing.append((file, path))
        for file, path in missing:
            self._download(file, path)
        return version

    @contextmanager
    def read(self, source_version_id: UUID, path: str, reader: str, expected_sha256: str):
        if not isinstance(reader, str) or reader not in _READERS:
            raise ValueError("unknown_source_reader")
        version = self.get_version(source_version_id)
        file = next((file for file in version.files if file.path == path), None)
        if file is None:
            raise ValueError("unknown_source_file")
        if file.sha256 != expected_sha256:
            raise ValueError("source_digest_mismatch")
        self._require_permission("read", version, file)
        with self._files.open_read(self._raw_path(version, file)) as stream:
            parser = _READERS[reader](
                stream,
                expected_sha256=expected_sha256,
                max_bytes=self._max_bytes,
                max_line=self._max_line,
            )
            records = parser.records()
            try:
                yield SourceRead(version, file, records)
                if not parser.completed:
                    raise ValueError("incomplete_source_read")
            finally:
                records.close()
