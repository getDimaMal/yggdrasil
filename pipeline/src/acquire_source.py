"""Acquire an exact registered source release on the owner's machine."""

import argparse
import json
from pathlib import Path

from core.file import FileService
from features.source import SourceService


def acquire(root, source_key, release, *, reader=None, max_bytes=None, timeout=None):
    approved = None

    def authorize(action, version, file):
        return (
            approved is not None
            and version == approved
            and file in approved.files
            and (action == "acquire" or (action == "read" and reader is not None))
        )

    limits = {
        key: value
        for key, value in (("max_bytes", max_bytes), ("timeout", timeout))
        if value is not None
    }
    source = SourceService(FileService(root), authorize=authorize, **limits)
    selected = source.select_version(source_key, release)
    if not selected.files:
        raise ValueError("missing_source_files")
    if reader is not None and reader != "jsonl_v1.py":
        raise ValueError("unknown_source_reader")
    if not all((selected.rights.license, selected.rights.attribution, selected.rights.reference)):
        raise ValueError("source_rights_not_authorized")

    print(json.dumps(selected.model_dump(mode="json", by_alias=True), ensure_ascii=False, indent=2))
    if (
        input("Reviewed rights for local acquisition and requested reading only? [yes/no] ")
        != "yes"
    ):
        raise ValueError("source_rights_not_authorized")
    approved = selected

    version = source.acquire(source_key, release)
    records = {}
    if reader is not None:
        for file in version.files:
            with source.read(version.id, file.path, reader, file.sha256) as result:
                records[file.path] = sum(1 for _ in result.records)

    return {
        "sourceVersionId": str(version.id),
        "directory": str(source.resolve_version_path(source_key, release).relative_to(root)),
        "files": [file.path for file in version.files],
        "verifiedRecords": records,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-key", required=True)
    parser.add_argument("--release", required=True)
    parser.add_argument("--reader", choices=["jsonl_v1.py"])
    parser.add_argument("--max-bytes", type=int, help="Override the per-file byte limit.")
    parser.add_argument("--timeout", type=int, help="Override the per-file timeout in seconds.")
    args = parser.parse_args(argv)

    try:
        result = acquire(
            Path(__file__).resolve().parents[2],
            args.source_key,
            args.release,
            reader=args.reader,
            max_bytes=args.max_bytes,
            timeout=args.timeout,
        )
    except (ValueError, OSError, EOFError) as error:
        parser.exit(1, f"Acquisition failed: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
