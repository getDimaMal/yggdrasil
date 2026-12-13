# Knowledge Pipeline

Imports academic standards, retrieves candidate correspondences and supports provisional scientific review. The initial dataset uses Washington and Virginia mathematics standards from Learning Commons v1.17.0. Neither candidates nor model decisions modify the canonical graph.

## Components

| Path | Responsibility |
|---|---|
| `src/sources.py` | Acquire and normalize source metadata |
| `src/matching.py` | Retrieve candidate correspondences |
| `src/review.py` | Build review tasks and context |
| `src/prepare_alignment.py` | Project tasks into the current scientific format |
| [`src/auditor/`](src/auditor/README.md) | Scientific review, bounded execution and evidence verification |
| `src/experiment_storage.py` | Finalize reviewed experiment data and verify local inventories |
| `src/validate_*.py` | Validate pinned data and experiment metadata |
| `tests/` | Pipeline tests |

## Verify (offline)

From the repository root, with Python 3.12 and Git supporting SHA-256:

```sh
export PYTHONPATH="$PWD/pipeline/src"
python -m unittest discover -s pipeline/tests -p 'test_*.py' -v
python pipeline/src/validate_manifest.py
python pipeline/src/validate_data.py
```

[Pipeline CI](../.github/workflows/knowledge-release-v01.yml) verifies a standalone snapshot without Git history. It includes the auditor tests. Merge and release candidates must not contain activation metadata. Ordinary CI makes no inference requests and needs no auditor secret.

## Reconstruct (network)

Rebuild the seven pinned v0.1 datasets in a temporary directory, without changing release files. This is a separate, explicitly approved network operation; the external source must remain available.

```sh
export PYTHONPATH="$PWD/pipeline/src"
out="$(mktemp -d)"
python pipeline/src/sources.py --output "$out/frameworks"
python pipeline/src/matching.py --case "$out/frameworks/framework_nodes.json" --output "$out/matching"
python pipeline/src/review.py --case "$out/frameworks/framework_nodes.json" --edges "$out/frameworks/hierarchy_edges.json" --matching "$out/matching" --output "$out/review"
python pipeline/src/validate_manifest.py --generated-root "$out"
```

CI runs this reconstruction only on explicit dispatch or the dedicated reconstruction push trigger. Source exports are pinned, not independently archived.

## Prepare current alignment tasks

Keep the historical v0.1 generator and data unchanged. For a new reviewed experiment, project an explicitly selected local task packet into the current [academic alignment v2](src/auditor/protocols/academic_alignment.json) format. Pair identities derive from ordered left/right contexts.

```sh
export PYTHONPATH="$PWD/pipeline/src"
python pipeline/src/prepare_alignment.py --input "$input_tasks" \
  --expected-sha256 "$input_sha256" --left-key "$left_field" \
  --right-key "$right_field" --output "$new_tasks"
```

Use a new output file. Record input/output hashes and field mapping; pin the tasks, protocol, rights evidence and prepared requests in the new profile. Task preparation does not establish rights or authorize inference.

## Auditor verification and execution

See the [Auditor README](src/auditor/README.md) for composition, contracts, safety limits, the execution lifecycle and [profile reconstruction/rehearsal](src/auditor/README.md#testing). Profile rehearsal uses fake transport and is separate from reconstruction of release datasets. Live execution requires fresh review and approval; completed experiments cannot be replayed.

## Data and evidence

See the [Data README](../data/README.md) for storage ownership, domain layout, manifest resolution, integrity, source rights and research evidence.

Use `experiment_storage.finalize_experiment(root, study_id, experiment_id, artifacts, provenance=...)` to register reviewed public JSON files already in their owning experiment directory. Supply each relative path, role and independently reviewed raw SHA-256. Finalization preserves input bytes, rejects unregistered files and creates the local inventory once. `export_experiment` writes reviewed objects or frozen bytes to a new directory and uses the same finalization. Neither edits the root manifest or authorizes execution. New JSON uses version 1 (sorted keys, two-space indentation, UTF-8, final LF); canonical object hashes use compact sorted UTF-8 JSON. Stored-byte hashes and historical source hashes are distinct. These storage conventions do not replace execution serialization or approval. `verify_experiment(root, manifest_path)` verifies registered local bytes without Git history or network access.
