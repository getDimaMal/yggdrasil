# Knowledge Pipeline

Supports preparation of research inputs, provisional scientific review and bounded experiment execution. The active data inventory contains only registered current research; historical prototypes do not constrain the current implementation.

## Components

| Path | Responsibility |
|---|---|
| `src/prepare_alignment.py` | Project tasks into the current scientific format |
| [`src/auditor/`](src/auditor/README.md) | Scientific review, bounded execution, source reconstruction and evidence verification |
| [`src/experiment_storage.py`](src/experiment_storage.py) | Finalize reviewed experiment data and verify local inventories |
| `src/data_paths.py` | Resolve registered data locations |
| `src/validate_alignment.py` | Offline candidate verification |
| `tests/` | Pipeline tests |

## Architecture contract

The target package layout aligns functional ownership with the [repository guidelines](../AGENTS.md). The component table above describes the current implementation until relocation is complete.

- `src/core/` owns independent integrity primitives and registered data inventory/storage. It does not import feature code. Do not unify serialization or hashing routines with different byte contracts.
- `src/features/auditor/` is one feature. Its direct functional owners are `experiment/` (source acquisition, reviewed inputs, request preparation, planning and authorization), `journal/` (state transitions and durable Git storage), `execution/` (bounded transport, attempts and result publication), and `protocols/` (pure scientific methods). Keep related code and tests together; do not introduce nested `features/`, `core/` or mandatory technical layers.
- Keep shared pure domain contracts as explicitly named modules at the Auditor common owner only when multiple owners need them. They are not global core utilities or parent orchestration. Compose the owners in Auditor root modules; inject cross-owner operations and observations rather than importing another owner's implementation. Pipeline-level entry points compose features and core.
- Use relative imports inside an owner and absolute imports of explicit public package APIs (`__init__.py`) across owners. The named shared contract modules expose only their own pure definitions, not an aggregate parent implementation. Do not import a sibling functional implementation, an ancestor's orchestration, deep internals or one's own public API. No cycles, wildcard exports, or import-time application I/O. Keep production independent of test infrastructure.
- Name Python packages and files in snake_case, with architectural suffixes only where meaningful (for example `journal/experiment_journal_model.py` and `journal/tests/test_experiment_journal_model.py`). Colocate unit tests; place cross-owner tests at their nearest common owner. Keep public API exports narrow and explicit.

### Compatibility and verification

Every migration step must preserve the existing commands below, the offline candidate CLI `pipeline/src/validate_alignment.py`, and the protected workflow's existing runner entry point `auditor.controllers.runner`. Preserve the path and exact bytes of `src/auditor/protocols/academic_alignment.json` while it is a pinned input or used by existing checks; resolve it explicitly rather than deriving it from the relocated module. A compatibility entry point may delegate to the owning implementation but must never duplicate it or broaden authority. Coordinate any breaking path change separately.

Use the existing architecture suite as the baseline, extending it alongside each relocation to cover resolved relative and absolute imports, public exports, cycles, tests, scientific purity and import-time I/O. Exercise negative examples of forbidden edges. Preserve each existing test scenario and the standalone offline snapshot verification, including data evidence, request bytes, authorization, CAS, replay protection, resource accounting, credential isolation and workflow admission. Keep protected workflow and activation path unchanged; no live inference or network reconstruction is implied by architectural verification.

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
