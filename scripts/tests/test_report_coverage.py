import json

import pytest

from scripts import report_coverage as coverage


def write_source(root, name):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    return path


def python_report(covered, total, branches, branch_total):
    return {
        "meta": {"branch_coverage": True},
        "files": {
            "scripts/example.py": {
                "summary": {
                    "covered_lines": covered,
                    "num_statements": total,
                    "covered_branches": branches,
                    "num_branches": branch_total,
                }
            }
        },
    }


def test_source_inventory_includes_unexecuted_files_and_excludes_tests(tmp_path):
    for name in (
        "pipeline/src/features/unexecuted.py",
        "pipeline/src/features/tests/test_hidden.py",
        "scripts/example.py",
        "scripts/tests/test_example.py",
        "web/src/untested.ts",
        "web/src/graph.fixture.ts",
        "web/src/test.test.tsx",
        "web/src/types.d.ts",
        "web/scripts/command.mjs",
    ):
        write_source(tmp_path, name)

    assert coverage.source_files(tmp_path, "pipeline") == {"pipeline/src/features/unexecuted.py"}
    assert coverage.source_files(tmp_path, "scripts") == {"scripts/example.py"}
    assert coverage.source_files(tmp_path, "web") == {"web/src/untested.ts", "web/scripts/command.mjs"}


def test_python_report_rejects_missing_sources(tmp_path):
    write_source(tmp_path, "scripts/example.py")
    write_source(tmp_path, "scripts/unexecuted.py")
    with pytest.raises(ValueError, match="missing=.*unexecuted.py"):
        coverage.file_counts(tmp_path, "scripts", python_report(1, 2, 1, 2))


def test_web_counts_report_separate_languages_and_weighted_totals(tmp_path):
    paths = [
        write_source(tmp_path, "web/src/features/graph-view/example.ts"),
        write_source(tmp_path, "web/scripts/example.mjs"),
    ]
    report = {
        str(path): {
            metric: {"covered": covered, "total": total} for metric in coverage.WEB_METRICS
        }
        for path, covered, total in zip(paths, (1, 9), (2, 10))
    }
    files = coverage.file_counts(tmp_path, "web", report)
    groups = coverage.coverage_groups(files, "web")
    assert groups["Total"]["lines"] == (10, 12)
    assert groups["TypeScript"]["lines"] == (1, 2)
    assert groups["JavaScript"]["lines"] == (9, 10)
    assert groups["web/src/features/graph-view"]["lines"] == (1, 2)
    assert "83.33%" in coverage.render_summary(groups, "web", {})


@pytest.mark.parametrize("covered, expected", [(8, 0), (7, 1)])
def test_regression_gate_returns_nonzero_and_reports_summary(tmp_path, monkeypatch, covered, expected):
    write_source(tmp_path, "scripts/example.py")
    report = tmp_path / "report.json"
    report.write_text(json.dumps(python_report(covered, 10, 2, 4)), encoding="utf-8")
    summary = tmp_path / "summary.md"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setitem(coverage.MINIMUMS, "scripts", {"Total": {"lines": 8000, "branches": 5000}})

    assert coverage.main(["scripts", str(report)]) == expected
    assert ("Coverage regression:" in summary.read_text(encoding="utf-8")) == bool(expected)


def test_branch_regression_is_not_hidden_by_line_coverage():
    groups = {"Total": {"lines": (10, 10), "branches": (1, 4)}}
    assert coverage.regressions(groups, {"Total": {"lines": 8000, "branches": 5000}}) == [
        "Total branches: 1/4 (25.00%) < 50.00%"
    ]
