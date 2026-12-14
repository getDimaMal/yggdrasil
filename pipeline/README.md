# Knowledge Pipeline

Supports preparation of research inputs, provisional scientific review and bounded experiment execution. The active data inventory contains only registered current research; historical prototypes do not constrain the current implementation.

## Components

| Path | Responsibility |
|---|---|
| `src/prepare_alignment.py` | Project tasks into the current scientific format |
| [`src/auditor/`](src/auditor/README.md) | Scientific review, bounded execution, source reconstruction and evidence verification |
| [`src/features/data_registry/`](src/features/data_registry/) | Registered data paths, local inventories and reviewed artifact finalization |
| `src/validate_alignment.py` | Offline candidate verification |
| `tests/` | Pipeline tests |

The data registry is a functional module independent of Auditor. The data registry exposes its API through `features.data_registry` with `pipeline/src` on the Python path; the existing top-level registry/storage modules are compatibility re-exports only. Use `load_data_inventory`, `build_path_index`, `discover_experiment_manifests` and `resolve_data_path` to inspect registered data; `finalize_experiment_inventory` and `verify_experiment_inventory` operate on stored evidence, not scientific validity or execution authority. `encode_stored_json` and object digests retain their distinct byte contracts. Registry unit tests live with their owner; inventory and retained evidence integration tests remain in `tests/`.

## Verify (offline)

From the repository root, with Python 3.12 and Git supporting SHA-256:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest pipeline
```

Use the [repository Python code quality commands](../README.md#python-code-quality) for linting and formatting.

[Knowledge Pipeline CI](../.github/workflows/knowledge-pipeline.yml) checks Python lint and formatting and verifies a standalone snapshot without Git history, including data inventories and retained finalized experiments. Ordinary CI candidates must not contain activation metadata or unregistered data files. No inference or auditor secrets are needed.

## Reconstruct (network)

For a separately selected registered experiment with a supported profile, reconstruct pinned requests and rehearse isolated publication using fake transport:

```sh
export PYTHONPATH="$PWD/pipeline/src"
python -m auditor.tests.readiness_cli --experiment-id "$experiment_id"
```

In Actions, select **CI · Knowledge Pipeline**, mode `reconstruct`, and the unique registered experiment directory ID. Pushes and pull requests always use offline verification. Manual mode defaults to offline. Reconstruction requires a reachable pinned source; it is not execution authority.

## Prepare current alignment tasks

Project an explicitly selected local task packet into the current [academic alignment](src/auditor/protocols/academic_alignment.json) format. Pair identities derive from ordered left/right contexts.

```sh
export PYTHONPATH="$PWD/pipeline/src"
python pipeline/src/prepare_alignment.py --input "$input_tasks" \
  --expected-sha256 "$input_sha256" --left-key "$left_field" \
  --right-key "$right_field" --output "$new_tasks"
```

Use a new output file. Record input/output hashes and field mapping; pin the tasks, protocol, rights evidence and prepared requests in the new profile. Task preparation does not establish rights or authorize inference.

## Auditor verification and execution

See the [Auditor README](src/auditor/README.md) for composition, contracts, safety limits, the execution lifecycle and testing. Live execution requires fresh review and approval; completed experiments cannot be replayed.

## Data and evidence

See the [Data README](../data/README.md) for storage ownership, domain layout, manifest resolution, integrity, source rights and research evidence.
