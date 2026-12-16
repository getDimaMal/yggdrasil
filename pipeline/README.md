# Knowledge Pipeline

Supports preparation of research inputs, provisional scientific review and bounded experiment execution. Sources and research artifacts have separate functional owners; historical prototypes do not constrain the current implementation.

## Components

| Path | Responsibility |
|---|---|
| `src/core/files/` | Root-bound file access, bounded reads, exclusive writes and shared JSON/digest primitives |
| `src/core/data_contract/` | Shared source and academic domain models, deterministic identifiers and integrity invariants |
| `src/prepare_alignment.py` | Project tasks into the current scientific format |
| [`src/features/auditor/`](src/features/auditor/README.md) | Scientific review, bounded execution, historical source reconstruction, experiment inventories and evidence verification |
| `src/features/sources/` | Source identities, release selection, rights and provenance |
| `src/validate_alignment.py` | Offline candidate verification |
| `src/pipeline_composition.py` | Compose Auditor through explicit feature APIs |
| `src/runner_controller.py` | Protected runner implementation; owner commands use `compose_auditor` directly |
| `tests/` | Pipeline tests |

Features own storage conventions, validation, size limits and publication decisions. Inject a shared `FileService(root)` from `core.files` into their domain services; it resolves canonical relative paths, rejects symlinks, reads bounded bytes and creates files exclusively with rollback on validation failure. `FileService` is the sole public export of `core.files`; its static JSON and digest methods preserve the distinct stored JSON, object and Git blob byte contracts. File access alone neither registers data nor authorizes use. The standard-library-only protected runner remains independent of the source registry and Pydantic.

Auditor owns experiment manifests, registered paths and historical aliases, verified through `ExperimentInventoryService(FileService(root))`. The source registry belongs to Sources, without a direct dependency between features. Cross-feature data integrity and retained evidence checks live in `pipeline/tests/`.

## Source registry

`SourceRegistryService` is the sole public export of `features.sources`. `SourceRegistryService(FileService(root))` reads the three format-v1 source registries as one validated snapshot. It uses `SourceService` for cross-collection integrity and exposes sources, versions and provenance in source order. Use `get_source(id)`, `get_version(id)` or `select_version(source_id, release)` for explicit selection. `resolve_version_path(source_key, release)` follows the [source directory convention](../data/README.md#source-registry-paths). Reading the registry does not acquire data, authorize use or change the experiment profile's independent pins.

## Verify (offline)

From the repository root, with the [Python environment](../README.md#python-environment) active and Git supporting SHA-256:

```sh
python -m pytest pipeline
```

Use the [repository Python code quality commands](../README.md#python-code-quality) for linting and formatting, and the [coverage commands](../README.md#test-coverage) for the offline Pipeline coverage report and separate line/branch gates.

[Knowledge Pipeline CI](../.github/workflows/knowledge-pipeline.yml) checks Python lint and formatting and verifies a standalone snapshot without Git history, including data inventories and retained finalized experiments. Ordinary CI candidates must not contain activation metadata or unregistered data files. No inference or auditor secrets are needed.

## Reconstruct (network)

For a separately selected registered experiment with a supported profile, reconstruct pinned requests and rehearse isolated publication using fake transport:

```sh
export PYTHONPATH="$PWD/pipeline/src"
python -m pipeline.tests.readiness_cli --experiment-id "$experiment_id"
```

In Actions, select **CI · Knowledge Pipeline**, mode `reconstruct`, and the unique registered experiment directory ID. Pushes and pull requests always use offline verification. Manual mode defaults to offline. Reconstruction requires a reachable pinned source; it is not execution authority.

## Prepare current alignment tasks

Project an explicitly selected local task packet into the current [academic alignment](src/features/auditor/protocols/academic_alignment.json) format. Pair identities derive from ordered left/right contexts.

```sh
export PYTHONPATH="$PWD/pipeline/src"
python pipeline/src/prepare_alignment.py --input "$input_tasks" \
  --expected-sha256 "$input_sha256" --left-key "$left_field" \
  --right-key "$right_field" --output "$new_tasks"
```

Use a new output file. Record input/output hashes and field mapping; pin the tasks, protocol, rights evidence and prepared requests in the new profile. Task preparation does not establish rights or authorize inference.

## Auditor verification and execution

See the [Auditor README](src/features/auditor/README.md) for composition, contracts, safety limits, the execution lifecycle and testing. Live execution requires fresh review and approval; completed experiments cannot be replayed.

## Data and evidence

See the [Data README](../data/README.md) for storage ownership, domain layout, manifest resolution, integrity, source rights and research evidence.
