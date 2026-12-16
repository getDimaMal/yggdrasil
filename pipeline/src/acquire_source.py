"""Acquire an exact registered source release on the owner's machine."""

import argparse
from pathlib import Path

from pipeline_composition import compose_source, confirm_source_acquisition


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-key", required=True)
    parser.add_argument("--release", required=True)
    parser.add_argument("--max-bytes", type=int, help="Override the per-file byte limit.")
    parser.add_argument("--timeout", type=int, help="Override the per-file timeout in seconds.")
    args = parser.parse_args(argv)

    try:
        source = compose_source(
            Path(__file__).resolve().parents[2],
            authorize=confirm_source_acquisition,
            max_bytes=args.max_bytes,
            timeout=args.timeout,
        )
        version = source.acquire(args.source_key, args.release)
    except (ValueError, OSError, EOFError) as error:
        parser.exit(1, f"Acquisition failed: {error}\n")
    print(version.model_dump_json(by_alias=True, indent=2))


if __name__ == "__main__":
    main()
