"""
Explicit offline projection of ordered source task contexts into alignment v2.

This command does not reconstruct external data, infer labels, issue rights
or authorize execution.
"""

import argparse
import json
from pathlib import Path

from auditor.models.integrity import HEX, digest, require
from auditor.protocols.academic_alignment import build_task, descriptors


def project_tasks(rows, *, left_key, right_key):
    require(
        isinstance(left_key, str)
        and isinstance(right_key, str)
        and left_key
        and right_key
        and left_key != right_key
        and "task_id" not in (left_key, right_key),
        "alignment_side_selection",
    )
    require(isinstance(rows, list) and bool(rows), "alignment_input")
    result, source_ids = [], set()
    for row in rows:
        require(
            isinstance(row, dict)
            and set(row) in ({left_key, right_key}, {left_key, right_key, "task_id"}),
            "alignment_input",
        )
        if "task_id" in row:
            ident = row["task_id"]
            require(
                isinstance(ident, str) and bool(ident) and ident not in source_ids,
                "alignment_input",
            )
            source_ids.add(ident)
        result.append(build_task(row[left_key], row[right_key]))
    require(len({t["task_id"] for t in result}) == len(result), "alignment_duplicate_pair")
    descriptors(result)  # Reject inconsistent source descriptors across pairs.
    return result


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "alignment_duplicate_key")
        result[key] = value
    return result


def prepare(input_path, output_path, *, expected_sha256, left_key, right_key):
    require(
        isinstance(expected_sha256, str) and HEX.fullmatch(expected_sha256),
        "alignment_input_digest",
    )
    with Path(input_path).open("rb") as stream:
        raw = stream.read(2_000_001)
    require(0 < len(raw) <= 2_000_000 and digest(raw) == expected_sha256, "alignment_input_digest")
    rows = json.loads(raw, object_pairs_hook=_unique_object)
    tasks = project_tasks(rows, left_key=left_key, right_key=right_key)
    result = (
        json.dumps(tasks, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2) + "\n"
    ).encode("utf-8")
    # Never overwrite existing release inputs, profiles or prepared tasks.
    with Path(output_path).open("xb") as stream:
        stream.write(result)
    return {
        "input_sha256": expected_sha256,
        "left_key": left_key,
        "right_key": right_key,
        "tasks_sha256": digest(result),
        "task_count": len(rows),
        "execution_authorized": False,
        "provider_calls": 0,
        "canonical_changes": 0,
    }


def main():
    description = __doc__.removeprefix("\n") if __doc__ is not None else None
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--left-key", required=True)
    parser.add_argument("--right-key", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            prepare(
                args.input,
                args.output,
                expected_sha256=args.expected_sha256,
                left_key=args.left_key,
                right_key=args.right_key,
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
