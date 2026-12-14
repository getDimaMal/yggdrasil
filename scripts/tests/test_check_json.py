import pytest

from scripts.check_json import READ_ONLY_JSON, check_repository, maintained_json, validate_json


@pytest.mark.parametrize(
    "content",
    [
        '{"key": 1, "key": 2}',
        '{"outer": [{"key": 1, "key": 2}]}',
        r'{"key": 1, "\u006bey": 2}',
        '{"key": }',
        '{"key": 1,}',
        '{"key": NaN}',
        '{"key": Infinity}',
        '{"key": -Infinity}',
    ],
)
def test_validate_json_rejects_invalid_documents(tmp_path, content):
    path = tmp_path / "input.json"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ValueError):
        validate_json(path)


def test_validate_json_allows_same_key_in_different_objects(tmp_path):
    path = tmp_path / "input.json"
    path.write_text('[{"key": 1}, {"key": 2}]', encoding="utf-8")

    validate_json(path)


def test_maintained_json_excludes_artifacts_and_dependencies(tmp_path):
    included = {
        *READ_ONLY_JSON,
        ".vscode/settings.json",
        "web/package-lock.json",
        "web/src/config.json",
        "examples/code-style/tsconfig.json",
        "root.json",
    }
    excluded = {
        "data/studies/example/pinned.json",
        "knowledge/generated.json",
        "pipeline/.auditor-activation.json",
        "raw/source.json",
        "web/node_modules/example/package.json",
        "web/dist/graph.json",
        "web/coverage/coverage-final.json",
        "web/playwright-report/result.json",
        "web/test-results/result.json",
    }

    for name in included | excluded:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")

    assert {path.relative_to(tmp_path).as_posix() for path in maintained_json(tmp_path)} == included


def test_check_repository_is_read_only_and_reports_failures(tmp_path, capsys):
    for name in READ_ONLY_JSON:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'{ "key": 1 }\n')

    before = {path: path.read_bytes() for path in maintained_json(tmp_path)}
    assert check_repository(tmp_path) == 0
    assert {path: path.read_bytes() for path in maintained_json(tmp_path)} == before

    path = tmp_path / READ_ONLY_JSON[0]
    invalid = b'{"a": 1, "a": 2}'
    path.write_bytes(invalid)

    assert check_repository(tmp_path) == 1
    assert "duplicate key" in capsys.readouterr().err
    assert path.read_bytes() == invalid
