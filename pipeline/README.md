# Knowledge Pipeline

- Research input preparation, provisional scientific review and bounded experiment execution.
- Separate source and experiment ownership; historical prototypes do not constrain the current implementation.

## Components

- `src/core/file/` — `FileService` (sole export): canonical root-relative paths, symlink rejection, bounded/streaming reads, exclusive writes and staged streaming publication and static JSON/digest methods preserving distinct byte contracts.
- `src/core/data_contract/` — shared source and academic contracts, deterministic IDs and integrity checks.
- [`src/features/auditor/`](src/features/auditor/README.md) — scientific review, execution, historical reconstruction and experiment inventory; `ExperimentInventoryService(FileService(root))` resolves registered paths and historical aliases and verifies stored artifacts.
- `src/features/source/` — source identities, release selection, rights and provenance.
- `src/acquire_source.py` — local source acquisition command.
- `src/prepare_alignment.py`, `src/validate_alignment.py` — task projection and offline candidate verification.
- `src/pipeline_composition.py` — explicit composition; owner commands use `compose_source` and `compose_auditor`.
- `src/runner_controller.py` — protected standard-library-only runner, independent of the source registry and Pydantic.
- `tests/` — cross-feature data integrity, retained evidence and integration tests.

- Features own paths, validation, size limits and publication decisions; compose through explicit APIs and inject `FileService(root)`.
- No direct sibling dependencies or implicit registration/authorization by file access.

## Source

- `SourceService(FileService(root), authorize=policy)` — sole public export; internally validates the version registry with `SourceContract` and resolves [release paths](../data/README.md#source-registry-paths). Metadata queries (`versions`, `relationships`, `get_version`, `select_version`, `resolve_version_path`) do not acquire or authorize data.
- `acquire(source_key, release)` verifies all file permissions and existing pins before downloading missing files. HTTPS only, exact URL, no redirects, 60-second socket timeout and elapsed deadline checks; 512 MiB per artifact by default. Stage and publish each verified original exclusively; a later failure can leave earlier verified files, but the operation does not return success. No overwrite of mismatched originals.
- Keep readers in `src/features/source/readers/` with versioned filenames (`<format>_vN.py`); register supported names explicitly in `SourceService`. Preserve existing versions when reading behavior changes.
- `read(source_version_id, path, reader, expected_sha256)` is an offline context manager. `reader="jsonl_v1.py"` selects the only supported reader by exact filename; no implicit latest version, path lookup or dynamic code loading. The context provides `version`, `file` and a single-use `records` iterator (original object in `value`, 1-based `line_number`). UTF-8 object records only, decimal values retained as `Decimal`, duplicate keys/nonfinite constants and blank lines rejected; 2 MiB line limit and the artifact limit apply. Do not publish derived data before successful full iteration and context exit (SHA-256 verified at EOF).
- `authorize(action, version, file)` is an explicitly supplied, trusted policy for `acquire` or `read`; exact `True` and known license/attribution are required. The policy must review rights/restrictions for the operation; metadata alone grants no permission. Per-record source rights remain in the original objects, without provider-specific interpretation. No live retrieval or normalized publication is performed by CI.
- `FileService` owns regular-file reads and staging/exclusive publication; source owns download bounds, raw paths and input integrity. Auditor retains its independent historical reader until normalized inputs are introduced.

```python
with source.read(version.id, file.path, "jsonl_v1.py", file.sha256) as result:
    for record in result.records:
        stage(record.value, record.line_number)
# Only a successful exit establishes a complete verified read.
```

## Acquire registered source originals (local)

Activate the [Python environment](../README.md#python-environment) and run from the repository root:

```sh
python pipeline/src/acquire_source.py --source-key learning-commons --release v1.17.0 \
  --max-bytes 2147483648 --timeout 900

python pipeline/src/acquire_source.py --source-key washington-ospi --release 2026
```

- Review the displayed exact release, rights, URL and SHA-256 of each file. Enter `yes` only if the applicable terms permit local acquisition of that file. All file permissions must be granted before download begins. This does not authorize reading or redistribution.
- Acquisition verifies original bytes; full JSONL parsing is a separate operation via `SourceService.read` with an explicitly supplied read policy.
- The Learning Commons command explicitly allows up to 2 GiB and 15 minutes per file for this pilot. Without overrides, the service retains its defaults (512 MiB and 60 seconds). Repeating the command verifies existing originals; mismatched files are never overwritten.
- Originals are saved under the registered release's `raw/` directory, ignored by Git by default. See [source registry paths and rights](../data/README.md#source-registry-paths). No data is published by this command.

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
