# Knowledge Pipeline

Imports academic standards, retrieves candidate correspondences and supports provisional scientific review. Current scope: pinned WA/VA mathematics data from Learning Commons v1.17.0. No automatic canonical graph changes.

## Components

| Path | Responsibility |
|---|---|
| `src/sources.py` | Acquisition and normalization |
| `src/matching.py` | Candidate retrieval |
| `src/review.py` | Review tasks and context |
| [`src/auditor/`](src/auditor/README.md) | Scientific review, execution and evidence verification |
| `src/validate_*.py` | Snapshot validation |
| `tests/` | Pipeline tests |

## Verify (offline)

Python 3.12, standard library and Git with SHA-256 support. Run from repository root:

```sh
export PYTHONPATH="$PWD/pipeline/src"
python -m unittest discover -s pipeline/tests -p 'test_*.py' -v
python pipeline/src/validate_manifest.py
python pipeline/src/validate_data.py
```

## Reconstruct (network)

```sh
out="$(mktemp -d)"
python pipeline/src/sources.py --output "$out/frameworks"
python pipeline/src/matching.py --case "$out/frameworks/framework_nodes.json" --output "$out/matching"
python pipeline/src/review.py --case "$out/frameworks/framework_nodes.json" --edges "$out/frameworks/hierarchy_edges.json" --matching "$out/matching" --output "$out/review"
python pipeline/src/validate_manifest.py --generated-root "$out"
```

[CI](../.github/workflows/knowledge-release-v01.yml) verifies standalone snapshots. Manual dispatch or the explicit reconstruction push trigger additionally checks byte-identical source-derived datasets. Retired development journals are no longer part of CI; the final experiment will have its own execution verification. No inference or production journal writes. Source availability is required; exports are not independently archived.

## Data and boundaries

- [Data manifest](../data/manifest.json): source versions, hashes, outputs and evidence.
- [Source rights](../data/sources/learning-commons/wa-va-lc-v1.17.0.json): preserve attribution, licensing, IDs and provenance; check rights for new uses. Source descriptions are not exported.
- Candidates are not accepted relations; hierarchy is not a prerequisite graph. Hashes establish integrity, not scientific correctness.
- Development trial outputs are retained in the [pre-cleanup archive](https://github.com/getDimaMal/yggdrasil/tree/archive/ygg-046-pre-cleanup), not in the active release data. The retained scientific protocol and source-rights record do not authorize a new experiment. Real inference requires [separate authorization](src/auditor/README.md#execution-safety).

[Detailed previous documentation](https://github.com/getDimaMal/yggdrasil/blob/2ae4fba3cdbe6e26b5bb31e810cf1f06621a421ab0dec119ab8ced3ecd06c161/pipeline/README.md) · [Historical record](https://github.com/getDimaMal/yggdrasil/blob/1b254ed874c9319d294a21c4ca292d993a0e3c93b8b264dbade876cd51adeb67/pipeline/README.md). Historical references are not current operating instructions.
