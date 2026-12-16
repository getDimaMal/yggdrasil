# Knowledge Pipeline

- Research input preparation, provisional scientific review and bounded experiment execution.
- Separate source and experiment ownership; historical prototypes do not constrain the current implementation.

## Components

- `src/core/file/` — `FileService` (sole export): canonical root-relative paths, symlink rejection, bounded reads, exclusive writes with rollback and static JSON/digest methods preserving distinct byte contracts.
- `src/core/data_contract/` — shared source and academic contracts, deterministic IDs and integrity checks.
- [`src/features/auditor/`](src/features/auditor/README.md) — scientific review, execution, historical reconstruction and experiment inventory; `ExperimentInventoryService(FileService(root))` resolves registered paths and historical aliases and verifies stored artifacts.
- `src/features/source/` — source identities, release selection, rights and provenance.
- `src/prepare_alignment.py`, `src/validate_alignment.py` — task projection and offline candidate verification.
- `src/pipeline_composition.py` — explicit composition; owner commands use `compose_auditor`.
- `src/runner_controller.py` — protected standard-library-only runner, independent of the source registry and Pydantic.
- `tests/` — cross-feature data integrity, retained evidence and integration tests.

- Features own paths, validation, size limits and publication decisions; compose through explicit APIs and inject `FileService(root)`.
- No direct sibling dependencies or implicit registration/authorization by file access.

## Source registry

- `SourceRegistryService(FileService(root))` — the sole public export of `features.source`; loads source versions (format 2) and version relationships (format 1), validates cross-collection integrity via `SourceService` and rejects flat-directory collisions.
- Source versions own their source key, title, rights and ordered raw-file descriptors. Exposes `versions` and `relationships` in stored order; select explicitly with `get_version(id)` or `select_version(source_key, release)`.
- `resolve_version_path(source_key, release)` follows the [source directory convention](../data/README.md#source-registry-paths).
- Registry reads do not acquire data, authorize use or change independent experiment pins.

## Verify (offline)

From the repository root with the [Python environment](../README.md#python-environment) active and Git supporting SHA-256:

```sh
python -m pytest pipeline
```

- [Lint and format](../README.md#python-code-quality); [coverage and line/branch gates](../README.md#test-coverage).
- [Knowledge Pipeline CI](../.github/workflows/knowledge-pipeline.yml) verifies lint, formatting, inventories and retained experiments in a standalone snapshot without Git history.
- Ordinary CI rejects activation metadata and unregistered data files; no inference or secrets.

## Reconstruct (network)

Reconstruct pinned requests for an explicitly selected registered experiment with a supported profile and rehearse isolated publication with fake transport:

```sh
export PYTHONPATH="$PWD/pipeline/src"
python -m pipeline.tests.readiness_cli --experiment-id "$experiment_id"
```

- Actions: **CI · Knowledge Pipeline**, mode `reconstruct`, unique experiment directory ID.
- Pushes and PRs use offline verification; manual mode defaults to offline.
- Requires a reachable pinned source; never authorizes execution.

## Prepare current alignment tasks

Project an explicitly selected local packet into the [academic alignment](src/features/auditor/protocols/academic_alignment.json) format; pair IDs derive from ordered left/right contexts.

```sh
export PYTHONPATH="$PWD/pipeline/src"
python pipeline/src/prepare_alignment.py --input "$input_tasks" \
  --expected-sha256 "$input_sha256" --left-key "$left_field" \
  --right-key "$right_field" --output "$new_tasks"
```

- Use a new output file; record input/output hashes and field mapping.
- Pin tasks, protocol, rights evidence and prepared requests in the new profile.
- Task preparation establishes neither rights nor inference authorization.

## Auditor verification and execution

- [Auditor README](src/features/auditor/README.md) — composition, contracts, limits, lifecycle and testing.
- Live execution requires fresh review and approval; completed experiments cannot be replayed.

## Data and evidence

- [Data README](../data/README.md) — storage ownership, layout, manifests, integrity, rights and evidence.
