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

Data is organized by owning domain rather than global processing stages:

- `data/sources/{source-id}/{source-version}/`: source rights, lawful originals when available, and `normalized/` datasets.
- `data/studies/{study-id}/candidates/{candidate-set-id}/`: derived candidate sets and prepared historical v0.1 inputs.
- `data/studies/{study-id}/experiments/{experiment-id}/`: frozen experiment inputs and infrastructure. A study may refer to several datasets; current scientific contracts remain limited to the supported pilot.
- `data/canonical/` and `data/releases/` are reserved, not implemented.

The manifest retains stable release IDs, original paths, previous paths and exact hashes. `data_paths.py` resolves registered aliases to current paths; callers still verify independent pins. Identical v2 protocol bytes are stored once in the first experiment. The historical profile and infrastructure documents are unchanged. Register new persisted inputs before loading them in a manifest-backed checkout. Temporary manifest-free fixtures use explicit local paths. Generated filenames and stage names remain stable for v0.1 reconstruction.

- [Data manifest](../data/manifest.json): pinned sources, datasets, evidence and implementation hashes.
- [Source rights](../data/sources/learning-commons/v1.17.0/wa-va-lc-v1.17.0.json): preserve provenance, attribution and licensing; recheck rights for new uses. Source descriptions are not exported.
- [Experiment profiles](../data/studies/wa-va-math/experiments/): reviewed inputs and infrastructure. Normalized results remain in their protected journals.
- [Archived trials](https://github.com/getDimaMal/yggdrasil/tree/archive/ygg-046-pre-cleanup) and [PR #6](https://github.com/getDimaMal/yggdrasil/pull/6): historical evidence, not execution instructions.

Hierarchy is not a prerequisite graph. Hashes establish byte integrity, not scientific correctness. No model decision is automatically accepted.
