import hashlib
import io
import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest
from core.data_contract import SourceContract
from core.file import FileService
from features.source import SourceService, source_service

RAW = b'{"title":"first","n":0.1234567890123456789012345}\r\n{"title":"second","x":[null,true,1]}'
URL = "https://example.org/export.jsonl"
READER = "jsonl_v1.py"
DIRECTORY = "data/sources/publisher-v1/raw"
PATH = f"{DIRECTORY}/nested/export.jsonl"


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _version(raw=RAW, *, rights=None, descriptors=None):
    return {
        "id": str(SourceContract.create_version_id("publisher", "v1")),
        "sourceKey": "publisher",
        "title": "Publisher",
        "version": "v1",
        "rights": rights
        if rights is not None
        else {
            "license": "CC-BY-4.0",
            "attribution": "Publisher",
            "restrictions": None,
            "reference": "https://example.org/rights",
        },
        "files": descriptors
        if descriptors is not None
        else [{"path": "nested/export.jsonl", "url": URL, "sha256": _sha(raw)}],
    }


def _registry(tmp_path, row):
    folder = tmp_path / "data/sources"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "source-versions.json").write_text(json.dumps([row]), encoding="utf-8")
    (folder / "source-version-relationships.json").write_text("[]", encoding="utf-8")
    return FileService(tmp_path)


class Response(io.BytesIO):
    def __init__(self, raw=RAW, *, url=URL, status=200, headers=None):
        super().__init__(raw)
        self._url = url
        self.status = status
        self.headers = headers or {}

    def geturl(self):
        return self._url


@pytest.fixture
def setup_source(tmp_path):
    files = _registry(tmp_path, _version())
    authorize = Mock(return_value=True)
    opener = Mock(return_value=Response(headers={"Content-Length": str(len(RAW))}))
    return files, authorize, opener


def _read(service, raw=RAW, *, path="nested/export.jsonl", reader=READER, digest=None):
    return service.read(
        SourceContract.create_version_id("publisher", "v1"),
        path,
        reader,
        _sha(raw) if digest is None else digest,
    )


def _write(files, raw):
    with files.create_stream(PATH) as stream:
        stream.write(raw)


def test_acquire_and_read_preserve_exact_bytes_values_and_context(setup_source):
    files, authorize, opener = setup_source
    service = SourceService(files, authorize=authorize, open_source=opener)
    version = service.acquire("publisher", "v1")
    assert service.versions == (version,)
    assert service.relationships == ()
    assert service.select_version("publisher", "v1") == version
    assert service.resolve_version_path("publisher", "v1") == files.resolve_path(
        "data/sources/publisher-v1"
    )
    assert files.read_bytes(PATH) == RAW
    assert files.list_files(DIRECTORY) == {PATH}
    request = opener.call_args.args[0]
    assert request.full_url == URL
    assert request.get_header("Accept-encoding") == "identity"
    assert opener.call_args.kwargs == {"timeout": 60}
    authorize.assert_called_once_with("acquire", version, version.files[0])
    with _read(service) as result:
        assert result.version == version
        assert result.version.rights.attribution == "Publisher"
        assert result.file == version.files[0]
        records = list(result.records)
    assert [record.line_number for record in records] == [1, 2]
    assert [record.value for record in records] == [
        {"title": "first", "n": Decimal("0.1234567890123456789012345")},
        {"title": "second", "x": [None, True, 1]},
    ]
    authorize.assert_called_with("read", version, version.files[0])
    assert service.acquire("publisher", "v1") == version
    assert opener.call_count == 1


@pytest.mark.parametrize("result", [None, False, 1, "yes"])
def test_denies_acquisition_and_read_without_explicit_permission(tmp_path, result):
    files = _registry(tmp_path, _version())
    opener = Mock(side_effect=AssertionError("unexpected network"))
    service = SourceService(files, authorize=Mock(return_value=result), open_source=opener)
    with pytest.raises(ValueError, match="source_rights_not_authorized"):
        service.acquire("publisher", "v1")
    with pytest.raises(ValueError, match="source_rights_not_authorized"):
        with _read(service):
            pytest.fail("unauthorized")
    opener.assert_not_called()
    assert not files.resolve_path(DIRECTORY).exists()


@pytest.mark.parametrize("field", ["license", "attribution"])
def test_missing_rights_do_not_grant_permission(tmp_path, field):
    row = _version()
    row["rights"][field] = None
    files = _registry(tmp_path, row)
    authorize = Mock(return_value=True)
    service = SourceService(files, authorize=authorize)
    with pytest.raises(ValueError, match="source_rights_not_authorized"):
        service.acquire("publisher", "v1")
    authorize.assert_not_called()


def test_registry_is_not_permission_and_empty_descriptors_are_not_acquisition(tmp_path):
    files = _registry(tmp_path, _version())
    service = SourceService(files)
    with pytest.raises(ValueError, match="source_rights_not_authorized"):
        service.acquire("publisher", "v1")
    files = _registry(tmp_path, _version(descriptors=[]))
    with pytest.raises(ValueError, match="missing_source_files"):
        SourceService(files).acquire("publisher", "v1")


def test_validates_all_file_permissions_before_download(tmp_path):
    row = _version()
    row["files"].append({"path": "other.jsonl", "url": URL, "sha256": _sha(RAW)})
    files = _registry(tmp_path, row)
    opener = Mock()
    service = SourceService(files, authorize=Mock(side_effect=[True, False]), open_source=opener)
    with pytest.raises(ValueError, match="source_rights_not_authorized"):
        service.acquire("publisher", "v1")
    opener.assert_not_called()
    assert not files.resolve_path(DIRECTORY).exists()


@pytest.mark.parametrize(
    ("raw", "url", "status", "headers", "error"),
    [
        (b"wrong", URL, 200, {}, "source_digest_mismatch"),
        (b"", URL, 200, {}, "empty_source_file"),
        (RAW, URL + "?redirect", 200, {}, "unexpected_source_redirect"),
        (RAW, URL, 302, {}, "unexpected_source_redirect"),
        (RAW, URL, 206, {}, "invalid_source_response"),
        (RAW, URL, 200, {"Content-Encoding": "gzip"}, "invalid_source_response"),
        (RAW, URL, 200, {"Content-Length": "not-a-number"}, "source_file_size"),
        (RAW, URL, 200, {"Content-Length": "0"}, "source_file_size"),
        (RAW, URL, 200, {"Content-Length": str(len(RAW) + 1)}, "source_content_length_mismatch"),
    ],
)
def test_failed_download_exposes_no_raw_file(tmp_path, raw, url, status, headers, error):
    files = _registry(tmp_path, _version())
    opener = Mock(return_value=Response(raw, url=url, status=status, headers=headers))
    service = SourceService(files, authorize=Mock(return_value=True), open_source=opener)
    with pytest.raises(ValueError, match=error):
        service.acquire("publisher", "v1")
    assert not files.resolve_path(PATH).exists()
    assert files.list_files(DIRECTORY) == set()


@pytest.mark.parametrize("headers", [{}, {"Content-Length": str(len(RAW))}])
def test_download_enforces_byte_limit(tmp_path, headers):
    files = _registry(tmp_path, _version())
    service = SourceService(
        files,
        authorize=Mock(return_value=True),
        open_source=Mock(return_value=Response(headers=headers)),
        max_bytes=8,
    )
    with pytest.raises(ValueError, match="source_file_size"):
        service.acquire("publisher", "v1")
    assert files.list_files(DIRECTORY) == set()


def test_network_defaults_reject_redirects_without_following(tmp_path, monkeypatch):
    files = _registry(tmp_path, _version())
    error = HTTPError(URL, 302, "Redirect", {}, io.BytesIO())
    opener = Mock(side_effect=error)
    build = Mock(return_value=SimpleNamespace(open=opener))
    monkeypatch.setattr(source_service, "build_opener", build)
    service = SourceService(files, authorize=Mock(return_value=True))
    with pytest.raises(ValueError, match="unexpected_source_redirect"):
        service.acquire("publisher", "v1")
    handler = build.call_args.args[0]
    assert handler.redirect_request(None, None, 302, None, None, "https://other.example") is None
    opener.assert_called_once()
    assert not files.resolve_path(PATH).exists()


@pytest.mark.parametrize("ticks", [[0, 0, 61], [0, 0, 0, 61]])
def test_timeout_never_publishes_partial_file(tmp_path, monkeypatch, ticks):
    files = _registry(tmp_path, _version())
    monkeypatch.setattr(source_service, "time", SimpleNamespace(monotonic=Mock(side_effect=ticks)))
    service = SourceService(
        files, authorize=Mock(return_value=True), open_source=Mock(return_value=Response())
    )
    with pytest.raises(TimeoutError, match="source_download_timeout"):
        service.acquire("publisher", "v1")
    assert files.list_files(DIRECTORY) == set()


def test_socket_failure_propagates(tmp_path):
    files = _registry(tmp_path, _version())
    service = SourceService(
        files, authorize=Mock(return_value=True), open_source=Mock(side_effect=TimeoutError)
    )
    with pytest.raises(TimeoutError):
        service.acquire("publisher", "v1")
    assert not files.resolve_path(PATH).exists()


def test_existing_mismatched_bytes_are_never_replaced(setup_source):
    files, authorize, opener = setup_source
    _write(files, b"other")
    service = SourceService(files, authorize=authorize, open_source=opener)
    with pytest.raises(ValueError, match="source_digest_mismatch"):
        service.acquire("publisher", "v1")
    assert files.read_bytes(PATH) == b"other"
    opener.assert_not_called()


@pytest.mark.parametrize(
    ("path", "reader", "digest", "error"),
    [
        ("../escape", READER, _sha(RAW), "unknown_source_file"),
        ("Nested/export.jsonl", READER, _sha(RAW), "unknown_source_file"),
        ("nested/export.jsonl", "../jsonl_v1.py", _sha(RAW), "unknown_source_reader"),
        ("nested/export.jsonl", "readers/jsonl_v1.py", _sha(RAW), "unknown_source_reader"),
        ("nested/export.jsonl", "jsonl_reader.py", _sha(RAW), "unknown_source_reader"),
        ("nested/export.jsonl", "jsonl_v2.py", _sha(RAW), "unknown_source_reader"),
        ("nested/export.jsonl", "jsonl.py", _sha(RAW), "unknown_source_reader"),
        ("nested/export.jsonl", None, _sha(RAW), "unknown_source_reader"),
        ("nested/export.jsonl", READER, "0" * 64, "source_digest_mismatch"),
    ],
)
def test_read_rejects_unknown_file_reader_or_pin(setup_source, path, reader, digest, error):
    files, authorize, opener = setup_source
    service = SourceService(files, authorize=authorize, open_source=opener)
    with pytest.raises(ValueError, match=error):
        with _read(service, path=path, reader=reader, digest=digest):
            pytest.fail("invalid read")
    authorize.assert_not_called()
    opener.assert_not_called()


def test_reader_is_offline_and_requires_complete_iteration(setup_source):
    files, authorize, opener = setup_source
    _write(files, RAW)
    service = SourceService(files, authorize=authorize, open_source=opener)
    with pytest.raises(ValueError, match="incomplete_source_read"):
        with _read(service) as result:
            assert next(result.records).line_number == 1
    assert list(result.records) == []
    opener.assert_not_called()


def test_read_detects_tampered_bytes_even_if_json_is_valid(setup_source):
    files, authorize, opener = setup_source
    _write(files, b'{"title":"changed"}\n')
    service = SourceService(files, authorize=authorize, open_source=opener)
    with pytest.raises(ValueError, match="source_digest_mismatch"):
        with _read(service) as result:
            list(result.records)
    opener.assert_not_called()


@pytest.mark.parametrize(
    "raw", [b"\n", b'{"x":1,"x":2}', b"[]", b"null", b'{"x":NaN}', b'{"x":\xff}', b"{bad}"]
)
def test_invalid_jsonl_record_not_accepted(tmp_path, raw):
    files = _registry(tmp_path, _version(raw))
    _write(files, raw)
    service = SourceService(files, authorize=Mock(return_value=True))
    with pytest.raises(ValueError, match="invalid_jsonl_record:1"):
        with _read(service, raw) as result:
            list(result.records)


def test_swallowed_read_error_still_fails_context(tmp_path):
    raw = b'{"valid":1}\n{bad}'
    files = _registry(tmp_path, _version(raw))
    _write(files, raw)
    service = SourceService(files, authorize=Mock(return_value=True))
    with pytest.raises(ValueError, match="incomplete_source_read"):
        with _read(service, raw) as result:
            assert next(result.records).line_number == 1
            with pytest.raises(ValueError, match="invalid_jsonl_record:2"):
                next(result.records)


@pytest.mark.parametrize("limits", [{"max_line": 3}, {"max_bytes": 3}])
def test_read_enforces_line_and_stream_limits(tmp_path, limits):
    files = _registry(tmp_path, _version())
    _write(files, RAW)
    service = SourceService(files, authorize=Mock(return_value=True), **limits)
    with pytest.raises(ValueError, match="source_read_limit"):
        with _read(service) as result:
            list(result.records)


def test_unsafe_local_symlink_is_rejected_before_network(setup_source, tmp_path):
    files, authorize, opener = setup_source
    raw = files.resolve_path(DIRECTORY)
    raw.parent.mkdir(parents=True)
    raw.symlink_to(tmp_path, target_is_directory=True)
    service = SourceService(files, authorize=authorize, open_source=opener)
    with pytest.raises(ValueError, match="unsafe_data_path"):
        service.acquire("publisher", "v1")
    opener.assert_not_called()


@pytest.mark.parametrize("limits", [{"max_bytes": 0}, {"max_line": True}, {"timeout": -1}])
def test_invalid_limits_are_rejected(setup_source, limits):
    files, _, _ = setup_source
    with pytest.raises(ValueError, match="invalid_source_limits"):
        SourceService(files, **limits)


def test_multiple_files_are_acquired_in_registry_order_and_only_verified_files_are_retained(
    tmp_path,
):
    row = _version()
    second_url = "https://example.org/other.jsonl"
    second = b'{"second":true}'
    row["files"].append({"path": "other.jsonl", "url": second_url, "sha256": _sha(second)})
    files = _registry(tmp_path, row)
    opener = Mock(
        side_effect=[
            Response(),
            Response(b"wrong", url=second_url),
            Response(second, url=second_url),
        ]
    )
    service = SourceService(files, authorize=Mock(return_value=True), open_source=opener)
    with pytest.raises(ValueError, match="source_digest_mismatch"):
        service.acquire("publisher", "v1")
    assert files.list_files(DIRECTORY) == {PATH}
    version = service.acquire("publisher", "v1")
    assert [file.path for file in version.files] == ["nested/export.jsonl", "other.jsonl"]
    assert [call.args[0].full_url for call in opener.call_args_list] == [
        URL,
        second_url,
        second_url,
    ]
    assert files.read_bytes(f"{DIRECTORY}/other.jsonl") == second


def test_non_redirect_http_error_propagates(tmp_path):
    files = _registry(tmp_path, _version())
    error = HTTPError(URL, 404, "Missing", {}, io.BytesIO())
    service = SourceService(
        files, authorize=Mock(return_value=True), open_source=Mock(side_effect=error)
    )
    with pytest.raises(HTTPError):
        service.acquire("publisher", "v1")
    assert not files.resolve_path(PATH).exists()


def test_empty_file_is_not_a_complete_read(tmp_path):
    files = _registry(tmp_path, _version(b""))
    _write(files, b"")
    service = SourceService(files, authorize=Mock(return_value=True))
    with pytest.raises(ValueError, match="empty_source_file"):
        with _read(service, b"") as result:
            list(result.records)


def test_acquire_rejects_mismatched_existing_later_file_before_network(tmp_path):
    row = _version()
    row["files"].append({"path": "other.jsonl", "url": URL, "sha256": _sha(RAW)})
    files = _registry(tmp_path, row)
    with files.create_stream(f"{DIRECTORY}/other.jsonl") as stream:
        stream.write(b"corrupt")
    opener = Mock()
    service = SourceService(files, authorize=Mock(return_value=True), open_source=opener)
    with pytest.raises(ValueError, match="source_digest_mismatch"):
        service.acquire("publisher", "v1")
    opener.assert_not_called()
    assert files.list_files(DIRECTORY) == {f"{DIRECTORY}/other.jsonl"}
