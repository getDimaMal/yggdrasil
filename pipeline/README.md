# Knowledge Pipeline v0.1

Python 3.12, standard library only. No environment secrets, historical commits,
or previous workflow artifacts are required. Run from the repository root.
The current implementation supports the pinned WA/VA mathematics experiment;
generic module names do not imply cross-country support.

## Verify the committed snapshot (offline)

```sh
export PYTHONPATH="$PWD/pipeline/src"
python -m unittest discover -s pipeline/tests -p 'test_*.py' -v
python pipeline/src/validate_manifest.py
python pipeline/src/validate_data.py
python pipeline/tests/test_scientific_review.py
```

GitHub Actions performs these checks inside an exported tree without .git.
File hashes are calculated directly, including Git blob SHA-256 identifiers
where recorded; no Git object lookup is required. Hashes check consistency
with the manifest, not independent authenticity or scientific correctness.

## Regenerate from pinned sources (network required)

```sh
out="$(mktemp -d)"
python pipeline/src/sources.py --output "$out/frameworks"
python pipeline/src/matching.py --case "$out/frameworks/framework_nodes.json" --output "$out/matching"
python pipeline/src/review.py --case "$out/frameworks/framework_nodes.json" --edges "$out/frameworks/hierarchy_edges.json" --matching "$out/matching" --output "$out/review"
python pipeline/src/validate_manifest.py --generated-root "$out"
```

Use a new output directory, never the tracked data directory. The workflow's
manual dispatch also runs reconstruction and compares all seven byte streams
with the tracked files. Ordinary pushes and PR checks run offline verification
only. Source downloads are digest-checked and bounded; source text is used
in memory and not exported by the pipeline. The original exports are not
independently archived; availability of the pinned supplier URLs is required.
Successful full rebuild: [48378884549](https://github.com/getDimaMal/yggdrasil/actions/runs/48378884549).

## Data contracts and provenance

`data/manifest.json` is the entrypoint. Each generated entry records its
layer, path, generating stage, input IDs, SHA-256, Git blob SHA-256 and byte
size. Implementation and evidence paths are pinned by byte-derived blob IDs.
Historical identifiers and original_path mappings preserve provenance only.

| Layer | Location under data/ | Contract |
|---|---|---|
| L0 | sources/learning-commons | External URLs, pinned version/hashes in manifest; source-specific rights record |
| L1 | normalized/learning-commons | Source nodes by ID, original framework, codes, grade labels, description hash, source links, attribution; hierarchy edges by ID and endpoints |
| L2 | candidates/wa-va-math | Directional top-ten candidates with similarity, reverse rank, exact-text hash evidence and grade-label evidence; stratified audit samples |
| L2 | reviews/wa-va-math/primary_tasks.json | Stable pair ID and both primary descriptors with ordered ancestor groups; no ranking scores |
| L3 | reviews/wa-va-math/ai | 32 preserved prior records (31 linked, one quarantined) and four attributed Groq results; see manifest prior_review_audit |
| L3 | reviews/wa-va-math/protocol.json | Static Groq instructions, response schema, encoding and parameters; not an execution client |
| L4 | reviews/wa-va-math/scientific_review.json | Four comparisons, rationale and evidence pointers, disagreement and unresolved status |
| L5 | not included | Canonical graph deferred until academic audit and integration review |

The seven generated files total 15,026,174 bytes: 4,117 source nodes
(including framework/grouping nodes), 4,114 hierarchy edges, 27,110 directional
candidates over 2,711 WA/VA requirements, and 96 primary review tasks. A
hierarchy edge is not a prerequisite edge; a retrieval candidate is not an
accepted semantic relation. Score thresholds and strata are not calibrated.

## Attribution, rights and limits

Source: Learning Commons Knowledge Graph v1.17.0, selected mathematics
frameworks Washington 2026, Virginia 2023 and Common Core. Original authors,
attribution statements, CASE identifiers and license URLs are preserved in
the normalized node/edge records; task and candidate IDs resolve to those
records. The selected credited rows carry [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Data here are adapted metadata, extracted hierarchy, computed candidate
rankings and provisional analytical paraphrases, not publisher-endorsed
alignments. See the [versioned source license](https://github.com/learning-commons-org/knowledge-graph/blob/v1.17.0/LICENSE.md)
and [scoped rights record](../data/sources/learning-commons/wa-va-lc-v1.17.0.json).
The latter records owner-provided catalog and retention-setting evidence,
not independent billing or account verification. This is not blanket
permission for other datasets or new API calls.

Four Groq comparisons use 5,883 historical tokens. Relation agreement 1/4,
grade-label agreement 4/4, one observed label/rationale contradiction; all
four unresolved. The prior 32 judgments are preserved, but only 31 resolve to the frozen tasks.
One record with an absent task ID is quarantined in the manifest and is not
eligible for analysis, benchmarking or graph integration. The batches' claimed
first-32 ordering is not confirmed. The four pilot comparisons are unaffected.
Historical source-verification status is not independently re-established.
Agreement is not accuracy, and exact model replay is not promised. No new
inference or graph modification is supported by v0.1. The original source
descriptions and complete rendered requests are not included.

Next: independent adjudication, configurable source/analysis strategies and
bounded inference only after review. See [roadmap](../ROADMAP.md).
