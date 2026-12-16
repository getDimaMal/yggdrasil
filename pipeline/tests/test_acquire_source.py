import hashlib
import io
import json
from unittest.mock import Mock

import acquire_source
import pytest
from core.data_contract import SourceContract
from features.source import source_service

RAW = b'{"name":"test"}\n'
URL = "https://example.org/export.jsonl"


class Response(io.BytesIO):
    status = 200
    headers = {"Content-Length": str(len(RAW))}

    def geturl(self):
        return URL


@pytest.fixture
def setup(tmp_path, monkeypatch):
    version = {
        "id": str(SourceContract.create_version_id("publisher", "2026")),
        "sourceKey": "publisher",
        "title": "Publisher",
        "version": "2026",
        "rights": {
            "license": "CC-BY-4.0",
            "attribution": "Publisher",
            "restrictions": None,
            "reference": "https://example.org/license",
        },
        "files": [{"path": "export.jsonl", "url": URL, "sha256": hashlib.sha256(RAW).hexdigest()}],
    }
    directory = tmp_path / "data/sources"
    directory.mkdir(parents=True)
    (directory / "source-version-relationships.json").write_text("[]", encoding="utf-8")
    registry = directory / "source-versions.json"
    registry.write_text(json.dumps([version]), encoding="utf-8")
    opener = Mock()
    opener.open.side_effect = lambda *args, **kwargs: Response(RAW)
    monkeypatch.setattr(source_service, "build_opener", lambda *args: opener)
    return tmp_path, registry, version, opener


def test_acquire_verifies_exact_bytes_and_jsonl(setup, monkeypatch, capsys):
    root, _, version, opener = setup
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    result = acquire_source.acquire(
        root, "publisher", "2026", reader="jsonl_v1.py", max_bytes=1024, timeout=5
    )
    path = root / result["directory"] / "raw/export.jsonl"
    assert path.read_bytes() == RAW
    assert result["sourceVersionId"] == version["id"]
    assert result["verifiedRecords"] == {"export.jsonl": 1}
    assert result["files"] == ["export.jsonl"]
    assert "https://example.org/license" in capsys.readouterr().out
    assert opener.open.call_args.kwargs == {"timeout": 5}
    assert acquire_source.acquire(root, "publisher", "2026")["verifiedRecords"] == {}
    assert opener.open.call_count == 1
    assert path.read_bytes() == RAW


def test_acquire_requires_explicit_rights_confirmation(setup, monkeypatch):
    root, _, _, opener = setup
    monkeypatch.setattr("builtins.input", lambda _: "no")
    with pytest.raises(ValueError, match="source_rights_not_authorized"):
        acquire_source.acquire(root, "publisher", "2026")
    opener.open.assert_not_called()
    assert not (root / "data/sources/publisher-2026").exists()


@pytest.mark.parametrize("field", ["license", "attribution", "reference"])
def test_acquire_rejects_missing_rights(setup, monkeypatch, field):
    root, registry, version, opener = setup
    version["rights"][field] = None
    registry.write_text(json.dumps([version]), encoding="utf-8")
    prompt = Mock(return_value="yes")
    monkeypatch.setattr("builtins.input", prompt)
    with pytest.raises(ValueError, match="source_rights_not_authorized"):
        acquire_source.acquire(root, "publisher", "2026")
    prompt.assert_not_called()
    opener.open.assert_not_called()


def test_acquire_rejects_unpinned_release_and_reader(setup):
    root, registry, version, opener = setup
    with pytest.raises(ValueError, match="unknown_source_version"):
        acquire_source.acquire(root, "publisher", "latest")
    with pytest.raises(ValueError, match="unknown_source_reader"):
        acquire_source.acquire(root, "publisher", "2026", reader="unknown.py")
    version["files"] = []
    registry.write_text(json.dumps([version]), encoding="utf-8")
    with pytest.raises(ValueError, match="missing_source_files"):
        acquire_source.acquire(root, "publisher", "2026")
    opener.open.assert_not_called()


def test_main_reports_success_and_errors(monkeypatch, capsys):
    acquire = Mock(return_value={"files": ["original.pdf"]})
    monkeypatch.setattr(acquire_source, "acquire", acquire)
    arguments = ["--source-key", "publisher", "--release", "2026"]
    acquire_source.main(arguments)
    assert json.loads(capsys.readouterr().out) == {"files": ["original.pdf"]}
    assert acquire.call_args.args[1:] == ("publisher", "2026")
    assert acquire.call_args.kwargs == {"reader": None, "max_bytes": None, "timeout": None}
    acquire.side_effect = ValueError("source_digest_mismatch")
    with pytest.raises(SystemExit) as error:
        acquire_source.main(arguments)
    assert error.value.code == 1
    assert "source_digest_mismatch" in capsys.readouterr().err
