import json
import os
import sys
from pathlib import Path

CONFIG_DIRECTORIES = (".vscode", "examples/code-style", "web")
EXCLUDED_DIRECTORIES = {
    ".git",
    ".venv",
    "__pycache__",
    "node_modules",
    "dist",
    "coverage",
    "playwright-report",
    "test-results",
    ".pytest_cache",
    ".ruff_cache",
}
READ_ONLY_JSON = (
    "data/manifest.json",
    "knowledge/graph.json",
    "pipeline/src/features/auditor/protocols/academic_alignment.json",
)


def unique_object(pairs):
    result = {}

    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key: {key!r}")
        result[key] = value

    return result


def reject_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


def validate_json(path):
    with path.open(encoding="utf-8") as stream:
        json.load(stream, object_pairs_hook=unique_object, parse_constant=reject_constant)


def maintained_json(root):
    paths = {root / name for name in READ_ONLY_JSON}
    paths.update(path for path in root.glob("*.json") if not path.is_symlink())

    for directory in CONFIG_DIRECTORIES:
        for current, dirs, names in os.walk(root / directory):
            current = Path(current)
            dirs[:] = [
                name
                for name in dirs
                if name not in EXCLUDED_DIRECTORIES and not (current / name).is_symlink()
            ]
            paths.update(
                current / name
                for name in names
                if name.endswith(".json") and not (current / name).is_symlink()
            )

    return sorted(paths)


def check_repository(root):
    paths = maintained_json(root)
    errors = []

    for path in paths:
        try:
            validate_json(path)
        except (OSError, ValueError, RecursionError) as error:
            errors.append(f"{path.relative_to(root)}: {error}")

    for error in errors:
        print(error, file=sys.stderr)

    if errors:
        return 1

    print(f"Validated {len(paths)} JSON files.")
    return 0


if __name__ == "__main__":
    sys.exit(check_repository(Path(__file__).resolve().parents[1]))
