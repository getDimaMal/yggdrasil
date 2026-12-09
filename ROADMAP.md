# Yggdrasil — Knowledge Pipeline & AI Auditor Roadmap

Status: working plan, 2026-12-09. Update this file in place as milestones are verified.
Scope: engineering pipeline for academic knowledge. The current academic audit remains primary;
cross-standard proposals must not be applied to the canonical graph until that audit is completed
and an explicit integration review takes place.

## Objective and constraints

- Reproducible acquisition, normalization, matching, analytical review and validation of educational sources.
- Zero additional paid API budget for the present phase; no personal computer required for routine runs.
- Public-repository standard GitHub Actions runners for repository-related tests and bounded experiments,
  subject to GitHub usage limits and terms; do not use Actions as an unrestricted inference service.
- Provider-neutral AI layer. No automatic paid fallback, paid-tier upgrade, or attempts to bypass quotas.
- Preserve original source occurrences, codes, edition, context, provenance and uncertainty.
- Add missing knowledge and propose reorganizations during cross-standard reconciliation; never
  automatically delete or merge canonical topics.
- Keep source texts out of public GitHub logs, commits and artifacts unless redistribution rights
  are verified. External API processing and public derivative-output rights must be checked separately.
- Keep credentials in GitHub environment Secrets. No secrets in prompts, source code or logs.

## Architecture

Source registry -> acquisition -> normalized source graph -> deterministic retrieval ->
review queue -> LLMProvider -> provisional analytical decisions -> independent validation ->
staging proposals -> explicit academic-graph review -> versioned CSV/JSON and visualization.

The source graph and Yggdrasil canonical graph are distinct. Retrieval scores are not semantic
confidence or evidence of curriculum gaps. The model does not receive repository write access.
A validated JSON schema is not a validated scientific judgment.

## Milestones

| ID | State | Deliverable | Acceptance gate |
|---|---|---|---|
| M0 | Pilot verified | WA, VA, CCSS import, exact matching, lexical baseline | Pinned source versions and hashes; reproducible tests |
| M1 | WA/VA sample rebuild verified; persistent checkpoints pending | Durable input manifests, regeneration and checkpoint storage | Restore frozen tasks without reliance on expiring artifacts; identical hashes |
| M2 | Synthetic live pilot verified | Provider-neutral adapter; Groq free-tier synthetic smoke test | No paid API calls, strict schema, credential isolation, 429 stops safely |
| M3 | Four-pair real-source pilot and independent restore verified | Real-source Groq pilot | Verify dataset/download rights and provider terms first; compare a fixed small sample to prior preliminary reviews |
| M4 | Planned | Bounded open-model CPU experiment on standard Actions runner | Pin model/runtime revision and verify license; measure runtime, peak memory, schema success and agreement on same sample |
| M5 | Planned | Quality benchmark and independent adjudication | Separate development and held-out groups, independent reference review, per-relation metrics and disagreement analysis |
| M6 | Bounded live synthetic queue verified; scheduled production gates pending | Autonomous bounded queue | Persist job state, idempotency, quota accounting, pause/resume, failure isolation, no duplicate submission on unknown outcomes |
| M7 | Planned | Expand US and multilingual sources | Source registry and rights checks; adapters for Europe, Russia, China; language-aware evaluation |
| M8 | Planned | Canonical integration | Existing academic audit complete, staged additions/reorganization reviewed, provenance retained, no automatic deletion, reversible graph revision |

M1 and M2 may proceed in parallel. The scoped M3 pilot is complete; broader real-source processing requires separate rights verification.
M4 is optional if free API performance is sufficient. M7 acquisition may be researched independently;
integration remains gated by the current academic audit.

## Free-provider policy

Primary candidate: Groq Free, openai/gpt-oss-120b, Chat Completions strict JSON Schema.
As documented on 2026-12-09, the published Free limits include 30 requests/minute,
1,000 requests/day, 8,000 tokens/minute and 200,000 tokens/day for this model.
Actual account limits and eligibility may differ. Read the console limits before use.
Use conservative configurable caps, not these advertised maxima; initially 4 synthetic
requests maximum, then 4 real pairs only after rights approval. A rate limit, exhausted
quota or unavailable model pauses the queue. No retry loops or provider switching to evade quotas.
Do not upgrade to a paid plan. Provider accounts and availability are user controlled.

Backup experiment: a small open-weight GGUF model on llama.cpp inside a standard Linux Actions
runner, with version/hash pinning, runtime and model-license checks, memory/time limits,
structured outputs and synthetic input first. This is experimental, not a proven free
production service. Keep existing paid OpenAI adapter disabled by default.

## Current evidence

- WA/CCSS lexical benchmark: 228 publisher-reference queries; TF-IDF Hit@10 227/228.
  This is selected positive-reference retrieval, not semantic accuracy.
- WA/VA bidirectional matching: 2,711 source requirements; 27,110 directional candidates;
  96 sampled queries. Similarity strata are not curriculum coverage estimates.
- Two committed provisional AI review batches contain 32 decisions. These are not independent
  ground truth; use for initial agreement checks only, with adjudication before evaluation claims.
- OpenAI pilot: five tests and four real-input dry-run tasks passed; zero API calls.
- Groq account Free and environment secret setup confirmed by owner. Groq adapter and common provider interface committed; six new mock tests and five existing tests passed, synthetic dry run passed. Live run 48347200240 stopped at first request with HTTP 403; no validated completions. Second owner-authorized synthetic test (48348034477), after model settings changed, also returned 403 at the first completion. A metadata-only access diagnostic was committed (38c2d04307201a45933a6c9b45e4ae39dc45144c0e97eb887ae5ab8389b58456); it requests no generation and logs only allowlisted error codes. Diagnostic run 48348220907 returned HTTP 403 with unclassified error on GET /openai/v1/models; no completion requests made. This indicates catalog access is also refused; the precise permission or service-side cause remains unknown. Owner subsequently demonstrated successful GPT-OSS-120B inference in Default Project Playground. This verifies interactive access, not API key validity. A single metadata-only diagnostic using documented curl transport was committed (3300303c8281267751315b64ccf15175f17481abb22d5eb3c06b9f4165acb492) to distinguish client incompatibility from account/network refusal; no model generation. Run 48349159508 returned HTTP 200 and target_listed=true with curl, verifying existing key and target catalog access from Actions. Prior urllib failures are client-dependent; exact edge rule not independently confirmed. Groq transport replaced with documented curl (secret via stdin, no retries or redirects), tests updated; one bounded synthetic completion test activated by commit 8495504acccf28cef8e24f44a9b6b4043769ea399dd62f096a4cf5c1027b39e4. Run 48349358059 completed successfully: 11/11 offline tests, two real Groq synthetic requests, two validated structured decisions and two expected relation matches. Recorded usage: 1,061 input and 451 output tokens (1,512 total). No real source statements sent, no accepted labels or canonical graph changes. Provider access and basic structured-output capability verified; this two-case smoke test is not an accuracy benchmark. No automatic retry or paid fallback.
- Learning Commons relationship export SHA-256 now pinned. Rebuild workflow committed to regenerate the WA/VA sample from original versioned sources and verify frozen task digest without old artifacts. End-to-end reproduction verified by run 48347435643: original primary task SHA-256 reproduced exactly without prior artifacts. Persistent checkpoints and broader source regeneration remain pending.
- Existing temporary artifacts expire 2026-12-23. Treat durable reproducibility as a priority.
- No accepted semantic labels or canonical graph changes recorded by this pipeline.
- Rights review 2026-12-09: public Learning Commons license page identifies US academic standards as open, with row-specific licenses and attribution; the dataset catalog page requires sign-in. Real-source API use remains gated pending exact download terms. Groq data controls state that inference content is not retained by default, except limited reliability/abuse logging for up to 30 days; Zero Data Retention is available to all customers. Account ZDR setting is not verified. No real source sent.
- M6: transactional SQLite attempt journal added (attempt_journal.py). Stable task/source/protocol/provider/model/request identity, pre-request reservation, conservative UTC daily and rolling-minute quotas, immutable terminal results, unknown outcomes blocked from automatic resubmission. Local journal verification run 48350306803 passed all 9 tests, including reopening the database, duplicate prevention, quota reservations and unknown outcomes. Aggregate Groq smoke evidence is committed in pipeline/audits/groq_synthetic_pilot_evidence.json.
- M3 real-source preflight: exact v1.17.0 license framework inspected through GitHub, current LC license documentation and Groq Services Agreement section 4.2/data controls reviewed. Authenticated catalog screenshots provided by owner confirm Math standards OPEN; row-level CC BY 4.0 evidence verified for the four-pair subset. Inference APIs ZDR enabled in owner screenshot. Rights record pipeline/source_rights/wa-va-lc-v1.17.0.json records limited four-pair authorization and binds pinned source/task hashes. wa_va_groq_preflight.py prepares first four frozen WA/VA pairs overlapping prior provisional review, verifies all primary and ancestor descriptors, recovers omitted author/jurisdiction from separately pinned framework metadata, records request hashes/sizes only, holds oversized requests without truncation. Dry workflow has no environment secret and no API call path. Run 48355645471 passed eight tests and verified 35 descriptors, four prepared requests, zero oversize, zero API calls. Prior judgments are not ground truth.
- M3 authorized live pilot: wa_va_groq_pilot.py, test_wa_va_groq_pilot.py and knowledge-wa-va-groq-pilot.yml added. Scope restricted to first four frozen WA/VA pairs; exact source/rights/request digests, pre-call durable leases, one request per rolling minute, four per day and conservative token reservations, missing/insufficient quota or unknown outcome stops processing. Provisional decisions include attribution for all verified context, source/version hashes, change notice and usage; prior judgments compared only after inference. Separate state/auditor-wa-va-groq-v1 branch; no raw request/response export, no paid fallback, no canonical changes. Owner requested continuation after providing OPEN catalog and enabled inference ZDR screenshots. Run 48357800378 passed all 27 offline regression tests and all three cloud jobs. Four provisional results persisted, 5,883 tokens, relation agreement 1/4 and grade-label agreement 4/4 with prior AI judgments (not ground truth). Independent restore verified without a provider call. Snapshot committed at 6899a19ff16b95a058d4d599ca0dee77d8e02a3f4955e6e6e920024922a9ab53. No production or general dataset approval.
- M6 bounded live synthetic queue: live_synthetic_queue.py, test_live_synthetic_queue.py, LIVE_SYNTHETIC_QUEUE.md and knowledge-live-synthetic-queue.yml added. Three original synthetic pairs, fixed manifest, at most two calls per rolling minute and 3 per day, heuristic reservation caps 7,500/min and 15,000/day. Run 48354508366 passed all 54 offline tests; first two live tasks completed with matching expected classifications, 768 + 778 actual tokens, 801 + 806 ms provider latency, and verified remote journal in state/auditor-queue-groq-v1. Provider quota headers recorded 998 daily requests and 7,234 minute tokens remaining after the second call. All four jobs subsequently verified successful, including the final one-task batch and read-only restore. Remote journal contains three provisional decisions matching expected synthetic relations, 2,322 actual tokens and mean provider latency approximately 860 ms. No further calls on restore. The next batch observes a 65-second local cooldown and only runs after successful first-batch completion; no automatic retries, no paid fallback, no real-source processing. Account Free status is owner-confirmed, not an independent billing check. Quota reservation is heuristic; other account callers are not covered. State ref protection, live operator authorization, real quota refresh and orphan reconciliation remain pending.
- M6 queue controls: queue_control.py, test_queue_control.py, QUEUE_CONTROL.md and knowledge-queue-control.yml added. Separate mock-only state/auditor-queue-control-mock-v1 branch; append-only hash-linked control history; status, pause, resume, exact mock quota acknowledgement, and abandonment of finished failed/unknown attempts without deletion or replay. Orphan leases remain held; ordinary resume does not override failures. Run 48353661080 passed 47/47 offline regression tests and all five cloud jobs, with preserved pause/resume history and independent restore. No real API, no real-source data. Actor labels are not authorization proof; real quota refresh, operator authorization, orphan reconciliation and state ref protection remain pending.
- M6 synthetic multi-task queue: synthetic_queue.py, test_synthetic_queue.py, SYNTHETIC_QUEUE.md, knowledge-synthetic-queue.yml added. Immutable ordered v1 manifest of three original synthetic tasks, at most two tasks per run, restored state in separate state/auditor-queue-mock-v1 branch, pre-call durable leases, deterministic next-task selection, conservative local and provider-reported quota guards, persistent failure pause, no automatic replay. Run 48352628177 passed 38/38 offline regression tests and all four cloud jobs; three synthetic tasks completed across two batches with independent read-only restore. Mock only; no live API, no real-source data or canonical changes. Authorized pause clearing and reconciliation, live quota policy, state-ref protection, real-source rights and scheduler remain pending. See SYNTHETIC_QUEUE.md.
- M6 synthetic worker pilot: run 48351776920 passed 30/30 unit tests and all five jobs (verify, mock-worker, mock-restore, live-worker, live-restore). One fixed synthetic Groq task was durably reserved before submission, classified wa_broader as expected, and saved with 542 input / 187 output tokens (729 total). Independent read-only runner restored the result with zero additional provider calls. Separate state/auditor-worker-mock and state/auditor-worker-groq branches contain synthetic-only state. No accepted labels, real-source transfer, or canonical graph modification. This is a one-task pilot, not a general production queue; branch protection, task manifests, persistent pause/reconciliation, quota integration and scheduler remain pending. See SYNTHETIC_WORKER.md.
- M6 cloud checkpoint pilot: git_checkpoint.py, checkpoint_demo.py and test_git_checkpoint.py added. Separate public state/auditor-synthetic branch stores SQLite and a matching JSON snapshot, containing mock-only tasks. Non-force push and verified remote head form the durability barrier; stale writers are rejected, failed/ambiguous pushes must not trigger provider requests. Run 48351083027 passed 13 unit tests and all reserve/recover/restore jobs on separate runners. Two leases persisted, one mock result recovered, one unknown outcome held; three duplicate/replay reservations blocked on final restore, zero provider calls. State commits d88355cfb96fcd868012ab980c9e1f7b62edf7e55e1fb4b3cdfcb9afbe403045 and 905c43f206095519f96a8a6ad8b4ecf3df9d0a9a7956856642f2b5f8cede7d8e verified. Fixed synthetic live orchestration now verified separately; real-source rights remain gated. The synthetic branch is not a production queue, has no real sources or secrets, and is not a tamper-proof store.

## Review and persistence contract

Stable task ID + source/version hashes + protocol version + provider/model/configuration identify
a review attempt. Preserve separate attempts; never silently overwrite decisions. Store original
paraphrased rationale, evidence IDs, relation, grade context, uncertainty and status.
Task states: pending, leased, provisional, needs_review, failed_retryable, failed_terminal,
approved. Approval requires independent review; a second model is a consistency check, not
automatically ground truth. Prevent accidental resubmission after ambiguous network failures.
Persist metadata and allowed outputs in versioned storage, not Actions artifacts alone.
Record actual usage and elapsed runtime; stop before configured quotas. No plaintext source
text in public logs or results unless authorized. Define a release-level licensing manifest.

## Activation checklist (owner)

1. Create or sign into a Groq account if available in your region; remain on Free.
2. Create a dedicated project/key, check account rate limits and data controls.
3. Create GitHub environment ai-auditor-pilot; set GROQ_API_KEY as an environment secret.
   Review deployment branch restrictions. Do not send the key in chat.
4. The first provider smoke test must use synthetic educational examples only.
5. Only enable real-source API processing once dataset/download permissions and output
   publication permissions are documented. No rights-approval flag until then.
6. Review the workflow before placing it on the default branch or enabling a schedule.
   Until this is explicitly reviewed, development remains on feature/knowledge-pipeline.

## Near-term finish line: Knowledge Pipeline v0.1 (release candidate)

Goal: open a reviewable Pull Request from feature/knowledge-pipeline to main,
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
| R06 | Running | Clean reproduction and regression | Run 48378884549, commit 31e339ede7fdecf1ab8aba150a629e4e012d4780ea63219ddfb31257131b9735: standalone exported-tree verification passed; full pinned external-source rebuild and seven byte comparisons in progress at last check. No historical commit fetch, inference or old artifacts. Main contains only YGGDRASIL_TASK.md; no application build or tests exist in main or this feature branch. Confirm terminal job result and logs before closing R06. |
| R07 | Pending | Documentation and final diff review | Provide repository entrypoint, directory/data-layer map, schema/lineage, reproduction commands, limitations and next steps; inspect entire main-to-feature diff, permissions, secret handling, license attribution, large files, workflow safety and application compatibility; resolve release-blocking issues |
| R08 | Pending | Open Pull Request | Open feature/knowledge-pipeline -> main only after R02-R07 acceptance evidence is recorded; include changes, test/run links, limitations and future work; owner reviews before any merge |

Execution rule: update this checklist in place after each verified milestone.
Record commit IDs, run IDs, file paths and hashes where relevant. Do not mark
a task done merely because code has been written or a workflow launched.
If a check fails, fix the blocker or explicitly narrow the deliverable and
record the limitation; do not expand the scope to unrelated engineering work.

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

### Baseline inventory (before release-plan update)

Compared main to feature/knowledge-pipeline on 2026-12-09: 126 commits ahead,
0 behind, 86 added files (27 workflows and 59 pipeline files); no existing
application files modified. Base and merge-base:
f576e580ab8ec8efc076e9ff986576ea8d57bb5785e44b7d9101546577d8762d.
This is an inventory, not a completed security, code or compatibility review.
The release review must recompute the final comparison.

### Explicitly deferred

Independent raw-data archive, complete benchmark and adjudication, more
sources/providers, general production queue, scheduled execution, state-ref
protection and orphan reconciliation, multilingual coverage, canonical graph
integration and UI features beyond regression compatibility. State branches
remain pilot evidence, not the final data repository.

## Next work

- Preserve the scoped M3 rights record (owner-provided OPEN catalog and inference ZDR screenshots, verified row-level licenses); verify new sources separately. Synthetic smoke evidence preserved; local journal and synthetic remote checkpoint barrier verified. Bounded synthetic end-to-end worker verified with durable pre-call reservations and post-call results. Versioned synthetic manifest, cross-runner batches and mock control log verified; bounded live synthetic queue verified end-to-end. M3 dry preflight and scoped rights review complete; bounded four-pair real-source pilot completed and attributed state independently restored. Finish the v0.1 release candidate above before expanding the evaluation. State protection, broader source rights, operator authorization, verified quota refresh and orphan reconciliation remain required before scheduled production.
- Extend verified artifact-independent rebuild to other pipeline inputs; assess state-branch protection, growth, concurrent writers and reconciliation before production use. General queue and scheduling are not enabled.
- Keep routine pushes dry. Live activation requires explicit authorization and verified source rights; the current approval is restricted to the four frozen real-source pairs.
- Record actual token use, response quality and model behavior in a fixed real-source pilot only after rights checks; decide whether CPU inference is worthwhile before expanding the queue.

## References

- Groq limits: https://console.groq.com/docs/rate-limits
- Groq structured outputs: https://console.groq.com/docs/structured-outputs
- Groq data controls: https://console.groq.com/docs/your-data
- Learning Commons license: https://docs.learningcommons.org/knowledge-graph/resources/license
- Specific catalog: https://platform.learningcommons.org/dataset-catalog/us-academic-standards
- Groq projects: https://console.groq.com/docs/projects
- GitHub Actions billing: https://docs.github.com/en/actions/concepts/billing-and-usage
- GitHub Actions limits: https://docs.github.com/en/actions/reference/limits
- Learning Commons dataset licensing: https://github.com/learning-commons-org/knowledge-graph/blob/v1.17.0/LICENSE.md
- Existing pilot: AI_AUDITOR.md
