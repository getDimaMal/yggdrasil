# Knowledge Pipeline

The pipeline imports academic standards, preserves their provenance, retrieves
candidate correspondences and supports provisional scientific review. It does
not automatically accept relations into the canonical academic graph or modify
the Atlas demonstration data.

The implemented scope is the pinned Learning Commons v1.17.0 WA/VA mathematics
dataset and bounded multi-agent experiment. The architecture is intended to
support additional sources and methods; those are not yet implemented.

## Architecture

| Component | Responsibility |
|---|---|
| `src/sources.py` | Digest-checked source acquisition and normalization |
| `src/matching.py` | Directional candidate retrieval |
| `src/review.py` | Review tasks and evidence context |
| `src/auditor/` | [Auditor domain](src/auditor/README.md): preparation, execution and research verification |
| `src/validate_*.py` | Snapshot validation entry points |
| `tests/` | Pipeline tests and current auditor test-discovery bridge |
| [`data/`](../data/) | Versioned source metadata, generated data and research evidence |

## Requirements and offline verification

Use Python 3.12 and the standard library, plus a Git executable supporting
SHA-256 repositories for storage tests. Run from the repository root.
Ordinary verification requires no provider credentials, external source
downloads, Git history or prior workflow artifacts.

```sh
export PYTHONPATH="$PWD/pipeline/src"
python pipeline/src/validate_research.py
python -m unittest discover -s pipeline/tests -p 'test_*.py' -v
python pipeline/src/validate_manifest.py
python pipeline/src/validate_data.py
python pipeline/tests/test_scientific_review.py
```

[Knowledge Pipeline CI](../.github/workflows/knowledge-release-v01.yml)
verifies an exported tree without `.git`. Git-backed local storage tests use
temporary repositories. See the auditor README for targeted test commands.

## Reconstruct from pinned sources

Network access to the pinned source URLs is required. Write only to a new
temporary output directory, never directly to tracked research data.

```sh
out="$(mktemp -d)"
python pipeline/src/sources.py --output "$out/frameworks"
python pipeline/src/matching.py --case "$out/frameworks/framework_nodes.json" --output "$out/matching"
python pipeline/src/review.py --case "$out/frameworks/framework_nodes.json" --edges "$out/frameworks/hierarchy_edges.json" --matching "$out/matching" --output "$out/review"
python pipeline/src/validate_manifest.py --generated-root "$out"
```

The workflow's manual dispatch (or its explicit reconstruction push trigger)
also checks all seven generated files byte-for-byte, reconstructs historical
requests, rehearses publication locally and reads the historical journal.
These additional checks need network access but make no model calls and do
not write to the production journal. Ordinary CI skips network reconstruction.
The pinned source exports are not independently archived; supplier availability
remains a prerequisite for reconstruction.

## Data and provenance

The [data manifest](../data/manifest.json) is the inventory of source versions,
rights, hashes, generated outputs and historical evidence. Keep source IDs,
codes, editions, attribution, hierarchy and uncertainty intact. Retrieval
candidates are not validated semantic relations, and hierarchy is not a
prerequisite graph. Hashes demonstrate integrity relative to reviewed pins,
not independent authenticity or scientific correctness.

Learning Commons Knowledge Graph v1.17.0 is the current source; selected
credited rows carry [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
See the [scoped rights record](../data/sources/learning-commons/wa-va-lc-v1.17.0.json)
and [source license](https://github.com/learning-commons-org/knowledge-graph/blob/v1.17.0/LICENSE.md).
Preserve attribution and licensing; source descriptions are used in memory,
not exported. Rights must be checked for each new source and use.

## Safety and development boundaries

- Keep scientific methods independent of source, provider and infrastructure.
- Preserve immutable evidence, original hashes, historical identities and
  journal history. New data formats do not rewrite historical records.
- No unrestricted inference, paid fallback, secret exposure, quota bypass,
  automatic canonical acceptance or unreviewed changes to the academic graph.
- New real executions require separate reviewed scope, rights, revision,
  free quota, durable reservation/claim and explicit authorization.
  See [auditor execution constraints](src/auditor/README.md#execution-safety).

The project backlog tracks planned work and status. Historical development and verification details
are preserved in the [pre-consolidation README](https://github.com/getDimaMal/yggdrasil/blob/1b254ed874c9319d294a21c4ca292d993a0e3c93b8b264dbade876cd51adeb67/pipeline/README.md); they are evidence,
not current operating instructions.
