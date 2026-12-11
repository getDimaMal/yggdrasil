# Knowledge Pipeline

Imports academic standards, retrieves candidate correspondences and supports provisional scientific review. Current scope: pinned WA/VA mathematics data from Learning Commons v1.17.0. No automatic canonical graph changes.

## Components

| Path | Responsibility |
|---|---|
| `src/sources.py` | Acquisition and normalization |
| `src/matching.py` | Candidate retrieval |
| `src/review.py` | Review tasks and context |
| [`src/auditor/`](src/auditor/README.md) | Explicitly composed scientific review, bounded execution and evidence verification |
| `src/validate_*.py` | Snapshot validation |
| `tests/` | Pipeline tests |

## Verify (offline)

Python 3.12, standard library and Git with SHA-256 support. Run from the repository root. These commands do not fetch external sources or call inference providers:

```sh
export PYTHONPATH="$PWD/pipeline/src"
python -m unittest discover -s pipeline/tests -p 'test_*.py' -v
python pipeline/src/validate_manifest.py
python pipeline/src/validate_data.py
```

The existing `tests/test_auditor.py` loader includes the auditor's mirrored unit tests and central integration, reproducibility and architecture suites. For auditor-only tests, use `PYTHONPATH=pipeline/src:pipeline/tests python -m unittest test_auditor -v`. See [Auditor testing](src/auditor/README.md#testing) for details.

## Reconstruct (network)

Separate, explicitly approved verification step; not ordinary CI. The commands below reconstruct the seven release datasets, not an AI experiment. Run from the repository root; set `PYTHONPATH` even in a fresh shell. Temporary outputs do not replace the pinned release files.

```sh
export PYTHONPATH="$PWD/pipeline/src"
out="$(mktemp -d)"
python pipeline/src/sources.py --output "$out/frameworks"
python pipeline/src/matching.py --case "$out/frameworks/framework_nodes.json" --output "$out/matching"
python pipeline/src/review.py --case "$out/frameworks/framework_nodes.json" --edges "$out/frameworks/hierarchy_edges.json" --matching "$out/matching" --output "$out/review"
python pipeline/src/validate_manifest.py --generated-root "$out"
```

[Pipeline CI](../.github/workflows/knowledge-release-v01.yml) verifies standalone snapshots without Git history on ordinary push/PR runs. Only manual dispatch or the explicit reconstruction push trigger additionally verifies byte-identical external-source datasets. Keep that trigger separate from routine refactoring. Retired development journals are no longer part of CI. Source availability is required; exports are not independently archived.

## Prepare current alignment tasks

The release v0.1 generator `src/review.py` and its WA/VA scientific document are
historically pinned; do not modify them to prepare a new experiment. The current
method uses the [academic alignment v2 document](src/auditor/protocols/academic_alignment.json)
and ordered `left` / `right` descriptor contexts. New pair IDs are derived from
canonical ordered context bytes. Old release IDs, labels and hashes are not reused.

For a separately reviewed future experiment, `src/prepare_alignment.py` projects
an explicitly selected, raw-SHA-256-pinned local task packet into neutral pairs.
The caller supplies the two field names, preserves their orientation and selects
an unused output file. The command creates only task metadata, not source rights,
preparation reports, execution approval or scientific results. Record the input
hash, field mapping and output hash when reviewing the new experiment. Do not
replace the v0.1 release files or run this step during ordinary CI.

```sh
export PYTHONPATH="$PWD/pipeline/src"
python pipeline/src/prepare_alignment.py --input "$input_tasks" \
  --expected-sha256 "$input_sha256" --left-key "$left_field" \
  --right-key "$right_field" --output "$new_tasks"
```

The v2 document and task packet must be independently pinned in the new profile
with matching reviewed source-rights evidence and newly prepared request hashes.
A profile still binds one source export/version; this change does not implement
cross-source ingestion.

## Auditor verification and execution

The auditor distinguishes the scientific protocol, current experiment profile, independently pinned infrastructure companion and owner approval. Its current contracts, resource limits and execution lifecycle are documented in the [Auditor README](src/auditor/README.md). There is no active live launch configuration. Offline integration uses fabricated data and isolated external dependencies; it does not establish real provider or infrastructure readiness.

The future explicit [current-profile verification command](src/auditor/README.md#testing) reconstructs pinned requests and rehearses their lifecycle locally with fake transport. It is separate from the dataset reconstruction above and requires an approved current-format profile and its independently supplied Git blob digest. Neither operation grants live execution authority. No provider requests, production journal writes or automatic canonical acceptance occur during these verification operations.

## Data and boundaries

- [Data manifest](../data/manifest.json): source versions, hashes, outputs and evidence.
- [Source rights](../data/sources/learning-commons/wa-va-lc-v1.17.0.json): preserve attribution, licensing, IDs and provenance; check rights for new uses. Source descriptions are not exported.
- Candidates are not accepted relations; hierarchy is not a prerequisite graph. Hashes establish integrity, not scientific correctness.
- Development trial outputs are retained in the [pre-cleanup archive](https://github.com/getDimaMal/yggdrasil/tree/archive/ygg-046-pre-cleanup), not in the active release data. The retained scientific protocol and source-rights record do not authorize a new experiment. Real inference requires [separate authorization](src/auditor/README.md#execution-safety).

[Detailed previous documentation](https://github.com/getDimaMal/yggdrasil/blob/2ae4fba3cdbe6e26b5bb31e810cf1f06621a421ab0dec119ab8ced3ecd06c161/pipeline/README.md) · [Historical record](https://github.com/getDimaMal/yggdrasil/blob/1b254ed874c9319d294a21c4ca292d993a0e3c93b8b264dbade876cd51adeb67/pipeline/README.md). Historical references are not current operating instructions.
