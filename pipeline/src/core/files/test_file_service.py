import json

import pytest

from core.files import FileService


def test_json_round_trip_and_digest_reproducibility():
    a = {"b": [1, True, None], "a": "λ"}
    b = {"a": "λ", "b": [1, True, None]}

    assert FileService.encode_stored_json(a) == FileService.encode_stored_json(b)
    assert json.loads(FileService.encode_stored_json(a)) == a
    assert FileService.object_sha256(a) == FileService.object_sha256(b)

    with pytest.raises(ValueError):
        FileService.encode_stored_json({"invalid": float("nan")})


@pytest.mark.parametrize(
    "value",
    ["", ".", "..", "a/../b", "/tmp/file", "a//b", "a/./b", "a\\b", "C:outside", "a\x00b", None],
)
def test_rejects_noncanonical_or_escaping_paths(tmp_path, value):
    files = FileService(tmp_path)
    with pytest.raises(ValueError, match="unsafe_data_path"):
        files.resolve_path(value)


def test_lists_and_reads_only_root_relative_paths(tmp_path):
    files = FileService(tmp_path)
    folder = tmp_path / "example"
    folder.mkdir()
    (folder / "nested").mkdir()
    (folder / "one.json").write_bytes(b"{}")
    (folder / "nested/two.json").write_bytes(b"[]")

    assert files.list_directories("missing") == ()
    assert files.list_directories("example") == ("example/nested",)
    assert files.list_files("example") == {"example/one.json", "example/nested/two.json"}
    assert files.read_bytes("example/one.json") == b"{}"
    assert files.read_bytes("example/one.json", maximum=2) == b"{}"
    with pytest.raises(ValueError, match="file_size"):
        files.read_bytes("example/one.json", maximum=1)
    with pytest.raises(ValueError, match="unsafe_data_path"):
        files.list_directories("example/one.json")


def test_rejects_symlink_traversal_and_listing(tmp_path):
    files = FileService(tmp_path)
    (tmp_path / "folder").mkdir()
    (tmp_path / "folder/link").symlink_to(tmp_path / "outside", target_is_directory=True)
    with pytest.raises(ValueError, match="unsafe_data_path"):
        files.read_bytes("folder/link/file.json")
    with pytest.raises(ValueError, match="unsafe_data_path"):
        files.list_directories("folder")
    with pytest.raises(ValueError, match="unsafe_data_path"):
        files.list_files("folder")


def test_exclusive_creation_and_failed_validation_rollback(tmp_path):
    files = FileService(tmp_path)
    with files.create_bytes("new.json", b"{}"):
        assert files.read_bytes("new.json") == b"{}"
    with pytest.raises(FileExistsError):
        with files.create_bytes("new.json", b"[]"):
            pytest.fail("Existing bytes must not be overwritten")
    assert files.read_bytes("new.json") == b"{}"
    with pytest.raises(ValueError, match="validation"):
        with files.create_bytes("rejected.json", b"[]"):
            raise ValueError("validation")
    assert not (tmp_path / "rejected.json").exists()


def test_preserves_distinct_byte_and_object_digests():
    raw = b'{"a":1}'
    stored = FileService.encode_stored_json({"a": 1})
    assert FileService.parse_json(raw) == FileService.parse_json(stored)
    assert (
        FileService.artifact_hashes(raw)["sha256"] != FileService.artifact_hashes(stored)["sha256"]
    )
    assert (
        FileService.artifact_hashes(raw)["git_blob_sha256"]
        != FileService.artifact_hashes(raw)["sha256"]
    )
    assert FileService.object_sha256(FileService.parse_json(raw)) == FileService.object_sha256(
        FileService.parse_json(stored)
    )
