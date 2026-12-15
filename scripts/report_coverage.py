import argparse
import json
import os
from pathlib import Path

PYTHON_METRICS = ("lines", "branches")
WEB_METRICS = (*PYTHON_METRICS, "functions", "statements")
WEB_SUFFIXES = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}
TEST_SUFFIXES = (".test", ".spec", ".fixture", ".mock")
# Basis points, rounded down from the measured offline baseline.
MINIMUMS = {
    "scripts": {"Total": {"lines": 8260, "branches": 7866}},
    "pipeline": {"Total": {"lines": 9678, "branches": 8907}},
    "web": {
        "Total": {"lines": 4356, "branches": 3989, "functions": 4152, "statements": 4350},
        "TypeScript": {"lines": 5795, "branches": 5537, "functions": 4639, "statements": 5792},
        "JavaScript": {"lines": 991, "branches": 967, "functions": 1904, "statements": 923},
    },
}


def source_files(root, profile):
    directories = {
        "scripts": ("scripts",),
        "pipeline": ("pipeline/src",),
        "web": ("web/src", "web/scripts"),
    }
    paths = set()

    for directory in directories[profile]:
        for path in (root / directory).rglob("*"):
            if not path.is_file() or "tests" in path.relative_to(root).parts:
                continue
            if profile == "web":
                if path.suffix not in WEB_SUFFIXES:
                    continue
                if path.name.endswith(".d.ts") or path.stem.endswith(TEST_SUFFIXES):
                    continue
            elif path.suffix != ".py" or path.name.startswith("test_"):
                continue
            paths.add(path.relative_to(root).as_posix())

    return paths


def file_counts(root, profile, document):
    metrics = WEB_METRICS if profile == "web" else PYTHON_METRICS
    if profile == "web":
        entries = {path: counts for path, counts in document.items() if path != "total"}
        base = root / "web"
    else:
        if not document["meta"]["branch_coverage"]:
            raise ValueError("Python coverage must include branches")
        entries = document["files"]
        base = root

    result = {}
    for path, entry in entries.items():
        name = (base / path).resolve().relative_to(root).as_posix()
        if profile == "web":
            counts = {
                metric: (entry[metric]["covered"], entry[metric]["total"]) for metric in metrics
            }
        else:
            summary = entry["summary"]
            counts = {
                "lines": (summary["covered_lines"], summary["num_statements"]),
                "branches": (summary["covered_branches"], summary["num_branches"]),
            }
        for covered, total in counts.values():
            if type(covered) is not int or type(total) is not int or not 0 <= covered <= total:
                raise ValueError(f"Invalid coverage counts: {name}")
        if name in result:
            raise ValueError(f"Duplicate coverage source: {name}")
        result[name] = counts

    expected = source_files(root, profile)
    if not expected or expected != result.keys():
        raise ValueError(
            f"Coverage source mismatch: missing={sorted(expected - result.keys())}; "
            f"unexpected={sorted(result.keys() - expected)}"
        )

    return result


def owner(path):
    parts = path.split("/")
    if parts[:4] == ["pipeline", "src", "features", "auditor"] and len(parts) > 5:
        return "/".join(parts[:5])
    if parts[:3] == ["pipeline", "src", "features"]:
        return "/".join(parts[:4])
    if parts[:3] in (["web", "src", "features"], ["web", "src", "pages"]):
        return "/".join(parts[:4])
    if parts[:2] == ["web", "src"]:
        return "/".join(parts[:2])
    if parts[0] == "pipeline":
        return "pipeline/src"
    return "/".join(parts[:-1])


def aggregate(rows, metrics):
    return {
        metric: (sum(row[metric][0] for row in rows), sum(row[metric][1] for row in rows))
        for metric in metrics
    }


def coverage_groups(files, profile):
    metrics = WEB_METRICS if profile == "web" else PYTHON_METRICS
    groups = {"Total": list(files.values())}
    for path, counts in sorted(files.items()):
        groups.setdefault(owner(path), []).append(counts)
        if profile == "web":
            language = "TypeScript" if Path(path).suffix in {".ts", ".tsx"} else "JavaScript"
            groups.setdefault(language, []).append(counts)

    return {name: aggregate(rows, metrics) for name, rows in groups.items()}


def format_rate(counts):
    covered, total = counts
    return f"{covered}/{total} ({100 * covered / total:.2f}%)" if total else "—"


def render_summary(groups, profile, minimums):
    metrics = WEB_METRICS if profile == "web" else PYTHON_METRICS
    header = "| Scope | " + " | ".join(metric.capitalize() for metric in metrics) + " |"
    divider = "| --- | " + " | ".join("---:" for _ in metrics) + " |"
    lines = [f"## Coverage: {profile}", "", header, divider]
    for name, counts in groups.items():
        rates = " | ".join(format_rate(counts[m]) for m in metrics)
        lines.append(f"| {name} | {rates} |")
    for name, limits in minimums.items():
        for metric, minimum in limits.items():
            lines.append(f"- Minimum {name} {metric}: {minimum / 100:.2f}%")

    return "\n".join(lines) + "\n"


def regressions(groups, minimums):
    failures = []
    for name, limits in minimums.items():
        for metric, minimum in limits.items():
            covered, total = groups[name][metric]
            if not total or 10000 * covered < minimum * total:
                failures.append(
                    f"{name} {metric}: {format_rate((covered, total))} < {minimum / 100:.2f}%"
                )
    return failures


def main(argv=None):
    parser = argparse.ArgumentParser(description="Report coverage and enforce measured minimums")
    parser.add_argument("profile", choices=MINIMUMS)
    parser.add_argument("report", type=Path)
    args = parser.parse_args(argv)
    try:
        document = json.loads(args.report.read_text(encoding="utf-8"))
        files = file_counts(Path.cwd().resolve(), args.profile, document)
        groups = coverage_groups(files, args.profile)
        minimums = MINIMUMS[args.profile]
        summary = render_summary(groups, args.profile, minimums)
        failures = regressions(groups, minimums)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Coverage report rejected: {error}")
        return 1

    if failures:
        details = "\n".join(f"- {failure}" for failure in failures)
        summary += f"\nCoverage regression:\n{details}\n"
    print(summary)
    if target := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(target).open("a", encoding="utf-8") as stream:
            stream.write(summary)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
