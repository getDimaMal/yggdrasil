import hashlib
import io
import json
from unittest.mock import Mock

import acquire_source
import pytest
from core.data_contract import SourceContract
from features.source import source_service
from pipeline_composition import compose_source, confirm_source_acquisition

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


def test_compose_source_acquires_exact_bytes(setup, monkeypatch, capsys):
    root, _, version, opener = setup
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    source = compose_source(root, authorize=confirm_source_acquisition, max_bytes=1024, timeout=5)

    result = source.acquire("publisher", "2026")
    path = source.resolve_version_path("publisher", "2026") / "raw/export.jsonl"
    assert path.read_bytes() == RAW
    assert str(result.id) == version["id"]
    assert "https://example.org/license" in capsys.readouterr().out
    assert opener.open.call_args.kwargs == {"timeout": 5}
    assert source.acquire("publisher", "2026") == result
    assert opener.open.call_count == 1
    assert path.read_bytes() == RAW


def test_source_policy_requires_confirmation_of_every_file(setup, monkeypatch):
    root, registry, version, opener = setup
    version["files"].append({**version["files"][0], "path": "second.jsonl"})
    registry.write_text(json.dumps([version]), encoding="utf-8")
    prompt = Mock(side_effect=["yes", "no"])
    monkeypatch.setattr("builtins.input", prompt)
    source = compose_source(root, authorize=confirm_source_acquisition)

    with pytest.raises(ValueError, match="source_rights_not_authorized"):
        source.acquire("publisher", "2026")
    assert prompt.call_count == 2
    opener.open.assert_not_called()
    assert not (root / "data/sources/publisher-2026").exists()


@pytest.mark.parametrize("field", ["license", "attribution", "reference"])
def test_source_policy_rejects_missing_rights(setup, monkeypatch, field):
    root, registry, version, opener = setup
    version["rights"][field] = None
    registry.write_text(json.dumps([version]), encoding="utf-8")
    prompt = Mock(return_value="yes")
    monkeypatch.setattr("builtins.input", prompt)
    source = compose_source(root, authorize=confirm_source_acquisition)

    with pytest.raises(ValueError, match="source_rights_not_authorized"):
        source.acquire("publisher", "2026")
    prompt.assert_not_called()
    opener.open.assert_not_called()


def test_source_policy_does_not_authorize_reading(setup, monkeypatch):
    root, _, _, _ = setup
    source = compose_source(root, authorize=confirm_source_acquisition)
    version = source.select_version("publisher", "2026")
    prompt = Mock(return_value="yes")
    monkeypatch.setattr("builtins.input", prompt)
    assert confirm_source_acquisition("read", version, version.files[0]) is False
    assert confirm_source_acquisition("publish", version, version.files[0]) is False
    prompt.assert_not_called()


def test_main_delegates_to_source_service(monkeypatch, capsys):
    source = Mock()
    source.acquire.return_value.model_dump_json.return_value = '{"files": ["original.pdf"]}'
    compose = Mock(return_value=source)
    monkeypatch.setattr(acquire_source, "compose_source", compose)
    arguments = ["--source-key", "publisher", "--release", "2026"]

    acquire_source.main(arguments)
    assert json.loads(capsys.readouterr().out) == {"files": ["original.pdf"]}
    source.acquire.assert_called_once_with("publisher", "2026")
    assert compose.call_args.kwargs == {
        "authorize": confirm_source_acquisition,
        "max_bytes": None,
        "timeout": None,
    }
    source.acquire.return_value.model_dump_json.assert_called_once_with(by_alias=True, indent=2)

    source.acquire.side_effect = ValueError("source_digest_mismatch")
    with pytest.raises(SystemExit) as error:
        acquire_source.main(arguments)
    assert error.value.code == 1
    assert "source_digest_mismatch" in capsys.readouterr().err


def test_main_does_not_accept_reader(monkeypatch, capsys):
    compose = Mock()
    monkeypatch.setattr(acquire_source, "compose_source", compose)
    with pytest.raises(SystemExit) as error:
        acquire_source.main(
            ["--source-key", "publisher", "--release", "2026", "--reader", "jsonl_v1.py"]
        )
    assert error.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err
    compose.assert_not_called()
