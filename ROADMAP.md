# Yggdrasil — development roadmap

Updated 2026-12-09. The academic audit is primary. The pipeline is a separate
research tool for comparing external educational requirements; no integration
into the canonical graph before that audit is completed and reviewed.

## Principles

- One technical issue, one feature PR into dev, one squash commit; main only receives approved release PRs from dev. Keep dev as a permanent branch. Close the technical issue after verified integration into dev (manual if main is the default branch).
- Preserve source codes, editions, context, attribution and uncertainty.
- Distinguish retrieval candidates, provisional AI judgments, and validated
  knowledge. No automatic approval, deletion or merging of canonical topics.
- No additional paid API budget. No paid fallback, quota bypass or unrestricted
  inference on GitHub Actions. Keep secrets outside commits/logs.
- Review each new source's access, processing and publication rights separately.
- Use compact reusable code and separately versioned scientific data.

## Release gates: Knowledge Pipeline v0.1 (release candidate)

Goal: open a reviewable Pull Request from feature/knowledge-pipeline to dev,
titled "feat: introduce reproducible knowledge pipeline v0.1". Do not merge,
tag, or publish a release until the owner reviews it.

Freeze the scientific scope to the existing Washington/Virginia mathematics
experiment and its supporting Common Core metadata/baseline. No additional
inference is needed. This is a reproducible research deliverable, not production
readiness or validated curriculum coverage. The current academic audit remains
independent and the canonical graph is not modified.

### Ordered release checklist

The self-contained v0.1 tree supersedes the earlier experiment archive and historical-object checks. Current paths are in data/manifest.json and pipeline/README.md. Squash merge and deletion of the feature branch are supported; historical references are informational only.

| ID | Status | Work package | Acceptance evidence |
|---|---|---|---|
| R01 | Done | Freeze scope and inventory changes | Four-pair pilot and independent restore completed in run 48357800378; attributed snapshot now in data/reviews/wa-va-math/ai/wa_va_groq_pilot_v1.json; initial main-to-feature comparison recorded below |
| R02 | Done | Versioned data and lineage manifest | Original manifest verified in run 48366038183 (21 then-available historical Git blobs, 2 source pins, 7 generated digests, 4 provisional reviews, 8 tests); current data/manifest.json v2 supersedes historical-object requirements, as verified at R05. |
| R03 | Done | Persist permitted intermediate data | Run 48366772095 completed freeze and independent offline restore. Seven exact JSON datasets committed, now under data/normalized, data/candidates and data/reviews (15,026,174 bytes), 4,117 nodes, 4,114 edges, 27,110 directional candidates, 96 primary tasks; 8,231 CC BY credited node/edge rows checked. Manifest records file hashes, Git blob IDs, sizes and attribution notice. No raw statements, API calls or canonical changes. |
| R04 | Done | Scientific review report | data/reviews/wa-va-math/scientific_review.json records all four pairs, unchanged model rationales, eight primary descriptors and ancestor IDs, 1/4 relation and 4/4 grade agreement, three disagreements and one observed internal direction contradiction. All four cases unresolved; direct source text unavailable in review session, no independent adjudication. Run 48367708368 passed eight manifest tests, report test and read-only checks; zero accepted labels, new provider calls or canonical edits. |
| R05 | Done | Minimal standalone code/data architecture | Prior consolidation and minimization verified in runs 48369190480 and 48371666881. Commit ae884e6cd9a4ae372e09cb7dfca57b9dd173e9da5c263e0f5bb473d1f5be64a6 separates pipeline/src, pipeline/tests and data/{sources,normalized,candidates,reviews}; 12 original evidence/data files moved by exact blob identity, static Groq protocol added, manifest v2 pins six current modules, seven generated datasets and six evidence files. Historical commit identifiers are informational only. Run 48374963299 exported the exact tree without .git and passed all 24 tests, verified all 7 datasets and four provisional comparisons with zero inference. Full external-source rebuild remains R06. |
| R06 | Done | Clean reproduction and regression | Run 48378884549 on commit 31e339ede7fdecf1ab8aba150a629e4e012d4780ea63219ddfb31257131b9735 completed successfully: 24 tests, standalone exported tree without .git, two pinned raw source exports, seven rebuilt datasets byte-identical to tracked files, six implementation and six evidence files verified, zero inference. Main and feature have no application build inputs; build N/A. |
| R07 | Done | Documentation and final diff review | Compact README and data contracts, scoped attribution/rights, one read-only workflow, no live inference or obsolete archive. Initial diagnostic runs 48380411720 and 48380530602 exposed one historical review ID absent from frozen tasks; manifest preserves original bytes and quarantines it, 31/32 linked, claimed first-32 order unconfirmed. Final run 48380723051 passed 26 tests and verified the disposition, seven datasets, six evidence files, six modules and four unaffected pilot comparisons. All semantic labels remain provisional. App build N/A. |
| R08 | Done | Open Pull Request | [PR #2](https://github.com/getDimaMal/yggdrasil/pull/2) initially opened against main and retargeted to dev. Issue #3 tracks this work. Integration includes the existing atlas MVP; both pipeline and application CI must pass. Owner review and squash merge into dev remain pending; main unchanged. |

Execution rule: update this checklist in place after each verified milestone.
Record commit IDs, run IDs, file paths and hashes where relevant. Do not mark
a task done merely because code has been written or a workflow launched.
If a check fails, fix the blocker or explicitly narrow the deliverable and
record the limitation; do not expand the scope to unrelated engineering work.

R07 provenance diagnostic (48380530602) found 31/32 historical AI records linked to frozen tasks, one absent task ID. Original bytes retained; manifest quarantine excludes that record from further analysis. Four pilot comparisons unaffected. Disposition verified in run 48380723051; no source-text adjudication or label acceptance.

### Data contract for v0.1

- L0 raw source: pinned external URLs, release, SHA-256, rights and access
  metadata. An independent archival copy is not required for this release;
  source availability is a documented dependency. Hashes cannot recover lost files.
- L1 normalized and L2 algorithmic: preserve the permitted metadata outputs,
  frozen task descriptors and candidate rankings, or a verified immutable
  content-addressed representation with a versioned manifest. Keep generated
  files distinct from canonical academic data.
- L3 model review: retain attributed decisions from both prior AI review and
  Groq; preserve attempt IDs and exact input/protocol provenance; keep scientific
  results separate from mutable SQLite worker state. Do not publish raw prompts
  or responses.
- L4 adjudication: a review report with explicit unresolved status is sufficient
  for this candidate. Agreement is not accuracy or independent ground truth.
- L5 canonical graph: out of scope; no modifications or integration.

## After v0.1 (not commitments to version numbers)

| Milestone | Deliverable / gate |
|---|---|
| M0–M3 | Pilot evidence retained in the manifest and AI files: import, lexical retrieval, source preflight, four-pair Groq comparison; not production coverage |
| M1 extension | Durable independent raw archive where permitted; configurable source registry and data contracts |
| M5 | Independent source-text adjudication and held-out benchmark; evaluate each relation and language; improve label/rationale consistency |
| M7 | Generalize matching and review beyond WA/VA via configuration and adapters; then extend US sources and Europe, Russia, China and disciplines |
| M2/M6 extension | Reintroduce bounded provider adapter and durable task execution only when needed: verify free quota, rights and explicit authorization; idempotent leases, unknown outcome holds, operator controls and state protection |
| M4 (optional) | Evaluate a pinned open-weight CPU model on appropriate cloud resources, subject to license, resource and usage limits |
| M8 | Compare with completed original academic audit, stage additions/reorganization for explicit review; preserve provenance; canonical graph CSV and generated JSON; UI integration |

Earlier synthetic pilots (not current operational components): provider smoke
48349358059, worker 48351776920, queue 48352628177, controls 48353661080,
bounded live queue 48354508366. These run IDs are historical context only;
no release dependency on them. General queue and scheduling are not enabled.

## Source and provider references

- Learning Commons v1.17.0 license: https://github.com/learning-commons-org/knowledge-graph/blob/v1.17.0/LICENSE.md
- Dataset catalog and applicable license: see data/sources/learning-commons/wa-va-lc-v1.17.0.json
- Groq quota and retention documentation: https://console.groq.com/docs/rate-limits and https://console.groq.com/docs/your-data
- GitHub Actions usage limits: https://docs.github.com/en/actions/reference/limits

Check current provider terms and account limits before any new API work.
