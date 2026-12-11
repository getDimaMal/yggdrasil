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

## Development boundaries

The project backlog is the single source of truth for planned work and status.
Keep source ingestion, normalization, matching, review and execution
independent of particular jurisdictions, disciplines and AI providers.
Extend through configuration and small adapters as needed; do not claim
support for sources not implemented and tested. Preserve source codes,
editions, context, attribution, uncertainty and the distinction between
retrieval candidates, provisional judgments and validated knowledge.
No automatic approval, deletion or merging of canonical topics. Integration
is deferred until completion and review of the independent academic audit.

No additional paid API budget, paid fallback, quota bypass or unrestricted
inference in CI. Check current provider terms, free quotas, account settings
and each source's access, processing and publication rights before new
inference. Keep secrets outside commits and logs. Use explicit authorization
and bounded execution, with durable attempt provenance and unknown-outcome
holds when live execution is introduced. Do not publish raw prompts or
responses. A durable independent source archive remains a separate future
deliverable where rights permit.

## Historical verification record (v0.1)

[PR #2](https://github.com/getDimaMal/yggdrasil/pull/2) was integrated into dev on
2026-12-09; this is not confirmation of a release on main.
The completed preparation checklist, exact historical run and commit IDs,
earlier synthetic experiments, source/provider references and original
release constraints are retained in the
[immutable pre-cleanup roadmap](https://github.com/getDimaMal/yggdrasil/blob/deff42c86fe7a963f1e82e6d7ccbc08034def5a7fbeb6e6cac6febd789523fce/ROADMAP.md).
It is a historical record, not an active work plan.

| Evidence | Historical run |
|---|---|
| Independent restore of seven permitted generated datasets | [48366772095](https://github.com/getDimaMal/yggdrasil/actions/runs/48366772095) |
| Four unresolved comparison report and read-only checks | [48367708368](https://github.com/getDimaMal/yggdrasil/actions/runs/48367708368) |
| Standalone export verification, without .git or inference | [48374963299](https://github.com/getDimaMal/yggdrasil/actions/runs/48374963299) |
| Seven byte-identical rebuilt datasets from two pinned exports | [48378884549](https://github.com/getDimaMal/yggdrasil/actions/runs/48378884549) |
| Historical review ID quarantine and provenance diagnostic | [48380530602](https://github.com/getDimaMal/yggdrasil/actions/runs/48380530602) |
| Final v0.1 verification: 26 tests, seven datasets, six evidence files, six modules | [48380723051](https://github.com/getDimaMal/yggdrasil/actions/runs/48380723051) |

The historical results are not fresh runs or independent scientific
adjudication. The 31 linked prior judgments and one quarantined record are
preserved; the four pilot comparisons remain unresolved. See
[manifest](../data/manifest.json) and the
[scientific review](../data/reviews/wa-va-math/scientific_review.json)
for machine-readable evidence. Hash checks demonstrate reproducibility and
integrity relative to the recorded manifest, not semantic correctness.

Provider references (check before use):
[Groq rate limits](https://console.groq.com/docs/rate-limits),
[Groq data settings](https://console.groq.com/docs/your-data),
[GitHub Actions limits](https://docs.github.com/en/actions/reference/limits).

## Multi-agent review pilot (Groq-only, v1)

The bounded WA/VA pilot uses three validator identities (GPT-OSS-120B,
Qwen 3.8 27B and GPT-OSS-20B), two model families and one provider. Four
historical judgments are reused; eight additional requests were authorized
once. This is not a general-purpose execution engine, an independent
benchmark, or authorization for further inference.

### Research data and evidence

New research records use a flat, functional layout under `data/reviews/`:
`manifests/` for frozen inputs and execution metadata, `results/` for
validator conclusions and comparisons, and `assessments/` for scientific review.
The shared filename identifies the research cohort; source, model, protocol
and provenance metadata remain in the records and the data manifest.
Existing v0.1 review records retain their original paths.
All three research records and both reconstructed historical configuration
snapshots are pinned in [the data manifest](../data/manifest.json).

| File | Purpose |
|---|---|
| [`manifests/wa-va-math-multi-agent-v1.json`](../data/reviews/manifests/wa-va-math-multi-agent-v1.json) | Immutable prepared task/request metadata, source and payload hashes, reservations; required by the offline plan and receipt validators |
| [`results/wa-va-math-multi-agent-v1.json`](../data/reviews/results/wa-va-math-multi-agent-v1.json) | Twelve provisional judgments, provenance, usage and disagreements |
| [`assessments/wa-va-math-multi-agent-v1.json`](../data/reviews/assessments/wa-va-math-multi-agent-v1.json) | Separate source-based AI-assisted post-hoc review of four pairs |

The three records are moved byte-for-byte; their schemas, original blob IDs
and historical links remain unchanged. The older v0.1 data, protocol, frozen
tasks and generated datasets are unchanged. The comparison records the status
at its own stage; the subsequent scientific review does not rewrite it.
Neither report changes the canonical graph.

Engineering diagnostics and rehearsal reports are historical, not runtime
inputs. All 18 original files and the detailed development record are retained
in [the archived evidence directory](https://github.com/getDimaMal/yggdrasil/tree/1d92cd64172ed9fbcd6d476434023479e32c1cffe1cfb13d9c0012784d7777e2/pipeline/evidence)
and [historical pipeline README](https://github.com/getDimaMal/yggdrasil/blob/1d92cd64172ed9fbcd6d476434023479e32c1cffe1cfb13d9c0012784d7777e2/pipeline/README.md).
Those records describe their original point in time, not current instructions.
The verified retention ref `archive/ygg-046-pilot-history` must not be deleted
until its replacement archive tag or equivalent protected ref is verified.
It also preserves the exact reviewed revision
`480c2398fa34c4086ac12ebe74cb995720757e67c2b11041d1650edfc31b0544`
and consumed activation
`b0298aa8ede1b834fe469cb44ea92b8fd3ca7956c7eab374f35770962ede5202`.
Branch cleanup and migration are separately tracked in YGG-060.

### Execution boundary

Ordinary CI and local verification run without model calls or auditor secrets.
Use mocks for execution tests. The completed one-shot academic workflow has
been removed from the active tree; the consumed activation file is absent.
Its exact configuration is retained in [the archived workflow](https://github.com/getDimaMal/yggdrasil/blob/1d92cd64172ed9fbcd6d476434023479e32c1cffe1cfb13d9c0012784d7777e2/.github/workflows/ygg046-academic-pilot.yml).
The historical workflow identity remains part of receipt validation; it is
not an active execution entry point. Never rerun the pilot or reuse its
approval. A future executor must be separately reviewed and authorized.
The production journal is
`refs/heads/feature/ai-auditor/reservation-journal`; keep its complete history
and do not merge it into dev or initialize a replacement journal.

- Maintain Environment `ai-auditor` with selected `dev` and
  `feature/ai-auditor/*` branches, no Environment administrator bypass,
  no main/general feature wildcard, tags or PR merge refs. Ruleset
  [29188133](https://github.com/getDimaMal/yggdrasil/rules/29188133)
  restricts creation, updates, deletion and non-fast-forward changes;
  Repository admin bypass is distinct from Environment bypass. Owner
  reported the Environment settings; current settings are not independently
  inspectable. Stop if protection is weakened. The agreed namespace migration
  to `system/ai-auditor/*` is future work, not the current configuration.
- Only `GROQ_API_KEY` is needed for this cohort. Keep secrets outside code,
  logs and command arguments. Any future live job must have read-only GitHub
  token permissions, gate credential use, and never inherit secrets. The
  archived pilot passed its key through stdin after gating.
- Any future live work needs separate reviewed authorization, exact revision,
  rights/attribution, account and free quota verification, exclusive API
  window, exact model/task/request set, call/token/size limits and expiry.
  Zero authorized paid budget, no paid fallback, no key/model rotation to
  bypass limits. Local caps 8,000 tokens/minute and 200,000/day are conservative,
  not proof of provider quota. Count runner usage too.
- Persist the reservation before sending, independently observe the exact
  first owner push run/job, publish the single-use claim with expected-head
  checks and readback. The runner validates actual context, source hashes and
  the claim before transport. Preserve at least 61 seconds after completion;
  no retry/fallback, hold unknown outcomes, fail closed on overrun.
- Only one batch may be open. A new reservation requires a published result
  or explicit owner-approved closure of the previous batch. An unclaimed
  batch can be closed as expired (after expiry) or interrupted. A claimed
  batch without a result may be closed as interrupted or unknown_outcome
  only after its execution window expires. Closure is terminal, retains all
  attempts and reserved tokens, never refunds budget, and cannot be reclaimed
  or finalized. Every transition is append-only and published with CAS/readback.
- Claim requires matching in-progress workflow and job records. Finalization
  requires the same repository, workflow ID/path, run/job IDs, first attempt,
  event, branch and activation SHA, with both workflow and job completed
  successfully. The trusted owner log reader fetches the exact verified
  repository/job. New claims retain observed metadata; new publication
  provenance derives from the checked records. Legacy receipts remain readable
  in their original format; old unobserved claims cannot authorize new live
  execution or publication. Metadata checks are not cryptographic attestation.
- Independently retrieve normalized log receipts, validate provenance, attempt
  coverage, timing, usage and digest; reject execution completion at or after
  expiry (including unknown outcomes). Publish pointer and bundle atomically
  with CAS/readback through the trusted owner controller. No runner write
  credentials. Never publish complete prompts, raw response envelopes or keys.
  Digests bind GitHub observations, not provider signatures.
- No automatic acceptance of relations, prerequisites or canonical graph
  changes. New work requires new reviewed scope and authorization.

The active model catalog is colocated in `auditor/config/`:
`providers.json` defines credential destinations and secret **names** (never
secret values); `models.json` defines model IDs and provider references.
The provider file is the single source of reviewed credential destinations.
Its Git blob SHA-256 pin in `config/loaders.py` is checked before catalog
resolution, runtime credential checks and transport; a caller-supplied catalog
cannot change the approved endpoint or key name. Provider changes require
review of both the file and its pin, not a duplicate Python connection map.
Adding a supported model changes catalog data, not the Provider class.
A validator binds a model, protocol and output cap. The catalog is not a
launch grant. The current catalog lists Groq only. The completed Groq cohort is reconstructed from the pinned
`data/reviews/manifests/wa-va-math-multi-agent-v1-config.json` snapshot,
not from the active catalog; historical IDs, request bodies and receipts
retain their original format. The snapshot was reconstructed from the
reviewed implementation during the refactor, not captured at execution time.
It contains only the three validators represented in the completed research;
unused experimental configurations are not part of the evidence snapshot.
The read-only reconstruction without `--groq-pilot` rebuilds only the original
Groq request; the full pilot reconstruction rebuilds all three recorded validators.
The runner checks the exact frozen plan, current validator configuration,
credential destination, curl support and execution window before CLAIM-READY,
then checks mutable prerequisites and the protected claim again before reading
the key. Historical framing uses pinned provider contracts without consulting
the current reviewed provider file. Active catalogs and transport still enforce
its pinned destination policy; a historical snapshot never authorizes a send. A new provider,
generic plan or new workflow requires separate review.

### Auditor architecture

Auditor is a functional domain of the Yggdrasil modular monolith. Its internal
architecture is domain-oriented MVC with application services, storages,
adapters and co-located tests. This is the organization of auditor, not a
mandatory layout for other pipeline domains. The completed WA/VA pilot remains a versioned method,
not a generic execution engine.

Internal architectural subsystems use implicit namespace packages (PEP 420).
Create `__init__.py` only for a justified functional or technical need, such
as a public package interface, packaging compatibility or test discovery.
Keep `auditor/__init__.py` as the public domain boundary. The central and
local test directories are implicit namespace packages, too: the pipeline
loader imports test modules by qualified name, not namespace recursion.
Do not add docstring-only package markers or replacement placeholder modules.
Imports remain absolute.

```text
pipeline/src/auditor/
  config/       providers.json, models.json, storage.json, experiments.json
                loaders.py, tests/
  models/       contracts.py, integrity.py, context.py, catalog.py,
                reservation.py, receipts.py, wire.py, tests/
  controllers/  composition.py, owner.py, runner.py, tests/
  services/     experiment.py, planning.py, authorization.py, owner.py,
                execution.py, runner.py, publication.py, research.py, tests/
  storages/     store.py, ledger.py, tests/
  adapters/     catalog.py, transport.py, github.py, sources.py, tests/
  protocols/    academic_alignment.py, tests/
  tests/        cross-component tests and shared support
```

Dependency direction (arrows are imports):

- Models depend only on other models; immutable contracts, canonical encoding,
  reservation transitions, replay checks and receipt accounting are independent
  of Git, SQLite, HTTP and the application services.
- Configuration loaders depend on models. Historical JSON loading is explicit,
  bounded and hash-checked. No active launch configuration is provided.
- Protocols depend only on pure models, not file readers, adapters,
  storage, services, provider selection or current execution policy. The pure wire contract is
  retained in models/wire.py to preserve exact historical request bodies and
  normalized receipt formats. It does not grant transport authority.
- Adapters depend on models and configuration readers. Active catalogs enforce
  the pinned provider destination policy; transport performs the external HTTP
  operation, and the GitHub adapter converts and checks external run/job
  metadata and checked-out Git facts. Source acquisition uses the bounded
  existing pipeline reader through adapters/sources.py. Metadata is not owner
  authorization.
- Storages depend on models and their own persistence mechanisms. Scientific
  identity and result checks are passed through StoreChecks. Git atomic
  compare-and-swap, history, readback and SQLite accounting remain here.
- Services coordinate the existing bounded pilot with an explicitly passed
  immutable experiment profile and scientific method: request preparation,
  reconstruction, planning, authorization, execution, owner transitions,
  claim waiting, result publication and semantic verification. No service
  imports the concrete WA/VA method or selects its historical profile. Owner lifecycle transitions use a checked storage transaction
  instead of directly manipulating temporary Git repositories. The runner
  receives the external readers, transport process, clock and output sink
  explicitly from its controller.
- Controllers expose the existing owner command boundary and one-shot runner.
  The composition boundary is controllers/composition.py; compose_experiment(id)
  selects a reviewed profile and supported scientific method from experiments.json.
  The retired historical entry point uses the separately pinned registry's
  historical_experiment selection. Registry membership is not live authorization.
  The retired runner has no default execution authority. No separate view is
  warranted: receipt lines are machine-readable historical contracts, not UI.

The public verification boundary is `auditor.verify_research()`; the existing
`pipeline/src/validate_research.py` entry point delegates to it. Owner commands
are exposed by `auditor.controllers.owner.OwnerController`, and the reviewed
runner entry point is `auditor.controllers.runner.main`. The bounded pilot
composition is `auditor.controllers.composition.pilot_store(configuration=...)`.
Storage, wire, adapter and service internals are not cross-domain APIs.

Historical provider/model parsing uses only the pinned catalog. Current
destination policy is read from the pinned providers.json by adapters/catalog.py
and enforced again by transport.
Protocol and experiment are distinct:
- **Protocol:** `protocols/academic_alignment.py` is the pure versioned
  academic alignment methodology with the historical WA/VA field and label
  codec. It renders context, validates decisions/evidence and compares an
  explicitly supplied cohort without fixed task IDs, provider, model count
  or a privileged reference validator. No I/O occurs in the method.
- **Experiment:** `config/loaders.py::load_experiment_profile()` accepts an
  explicitly selected profile path, independently reviewed blob pin and repository
  root. `config/experiments.json` declares experiment IDs, method IDs and pinned
  profile references; `load_experiment_registry()` verifies its independent
  reviewed Git blob pin before composition. The historical entry references
  `data/reviews/manifests/wa-va-math-multi-agent-v1-profile.json`. Its references
  preserve all existing evidence bytes and pins; the loader resolves only paths
  within data/, checks bounded reads and rejects duplicate keys or digest
  mismatches. The pinned preparation manifest supplies the ordered task IDs and
  resource values; the profile supplies the remaining execution-only limits and
  validator selection. The loader constructs an immutable `ExperimentProfile`
  (models/context.py) with the original verified bytes and source provenance.
  The profile is not execution authority; the v1 journal codec retains its
  existing bound of 12 attempts. New profile and validator snapshot schemas use
  a neutral schema name and a separate integer version (for example
  `"schema": "experiment-profile", "version": 1`). The original validator
  snapshot retains its exact legacy schema identifier and bytes; the loader
  supports both explicitly defined v1 representations, rejecting unknown versions.
  The new profile is registered in the release inventory, whose other evidence
  entries and original historical artifacts are unchanged.
- **Execution:** `services/experiment.py::Experiment` combines the explicitly
  passed profile and method, builds the preserved wire requests, reconstructs
  inputs with an injected bounded reader/verifier and binds receipt identities.
  Planning, authorization, publication and runner services receive the
  experiment explicitly; no global mutable cache, registry or container.
- **Evidence:** Original research bytes, request/payload hashes, receipts,
  result and assessment schemas, journal and archive provenance are unchanged.
  The historical semantic verifier checks the selected profile against the
  release index; the independently reviewed pins are the trust source, not
  the mutable index. Receipt/approval schema names and the historical scope
  remain serialized v1 compatibility contracts, not new universal contracts.

The source adapter is still a temporary bridge to the existing Learning
Commons pipeline. The selected profile supplies the pinned URL, source digest
and release, not today's global URL or RELEASE. Complete source registry and
adapter separation remain YGG-049/050. The old scientific direction labels
remain until YGG-059; full universal data/engine work and physical data migration
remain outside YGG-046. No new provider, execution scope, storage backend or
launch workflow is introduced.

Infrastructure is separate from the scientific protocol:
- `storage.json` defines the exact current remote, journal ref, genesis and
  read-only policy. `load_storage_configuration()` explicitly reads and checks
  its reviewed SHA-256 pin; changes require review of the configuration and
  pin, not changes to Git algorithms. `GitReservationStore` takes a validated
  immutable `StoreConfiguration`; fetch, lease, push and readback use the same
  ref. Probe configuration is confined to offline test support. No journal
  ref, genesis, archive or history was migrated.
- [`wa-va-math-multi-agent-v1-infrastructure.json`](../data/reviews/manifests/wa-va-math-multi-agent-v1-infrastructure.json)
  lives beside the historical validator snapshot in `data/reviews/manifests/`,
  not in the active auditor config. It is a hash-pinned **reconstruction** of the retired
  workflow identity from reviewed source and observed workflow metadata, not
  an original capture of launch configuration. Existing run/job IDs, revision,
  receipts and experiment manifests remain in their original historical records.
  Legacy receipt verification receives this snapshot through the immutable
  historical profile, never current storage or execution configuration. The store also selects the pinned historical identity
  for observed receipts with the exact archived workflow provenance. The snapshot cannot authorize execution.
- There is intentionally no active runtime.json or live launch configuration.
  Metadata validation takes an explicit `WorkflowIdentity`. A live runner or
  owner controller additionally needs an externally reviewed `ExecutionContext`
  binding workflow identity, exact storage configuration and reviewed revision.
  The default runner entrypoint fails closed before reading activation data,
  reconstructing sources, reading the journal or accepting credentials. An
  activation file cannot supply this context. The owner/controller trust boundary
  and protected-ref authorization remain external; matching configuration
  values, hashes or metadata is not an execution grant.
- The existing v1 plan and receipt serialization, owner approval schema, wire
  marker and exact pilot budget/spacing policy are retained. The latter are
  versioned experiment rules, not universal provider limits. The transport
  credential destination policy remains independently pinned, separate from
  editable model catalogs. Runtime rejects named credentials and other API-key
  environment variables.
  A future live deployment requires separate reviewed composition and a
  historical verification context for any new research records.

Local rehearsal helpers live in auditor/tests/support; the remote handoff
and empty-journal diagnostic probes are retained only in the
[historical archive](https://github.com/getDimaMal/yggdrasil/tree/1d92cd64172ed9fbcd6d476434023479e32c1cffe1cfb13d9c0012784d7777e2/pipeline/src).
Tests guard import-time I/O, dependency direction and cycles, pure protocol
independence with unrelated synthetic inputs and varying cohort sizes,
profile integrity and isolation, byte-identical historical request framing,
archived owner plan hash, frozen identities, durable claim and receipt validation. The 35 pinned public descriptors are reconstructed
only when explicitly requested through the existing read-only source path;
ordinary CI does not acquire source text for the pilot.

The top-level pipeline/tests/test_auditor.py loader deterministically imports
all central and co-located test modules by qualified name. Import failures,
empty test modules and duplicate IDs fail verification. Local tests live next
to their subsystem; cross-component rehearsals and shared fixtures live under
`auditor/tests/`. To run only the auditor from the repository root:

```sh
PYTHONPATH=pipeline/src:pipeline/tests python -m unittest test_auditor -v
# Individual subsystem test modules (standard unittest):
PYTHONPATH=pipeline/src python -m unittest auditor.models.tests.test_journal -v
PYTHONPATH=pipeline/src python -m unittest auditor.adapters.tests.test_github -v
```

The historical source reconstruction diagnostic remains
`python -m auditor.tests.support.readiness_cli --verify-frozen-groq` (with the same
PYTHONPATH). It is not a live execution entrypoint. No diagnostic CLI is
invoked by ordinary CI. A temporary [read-only verification run 48617590984](https://github.com/getDimaMal/yggdrasil/actions/runs/48617590984)
reconstructed all 35 pinned descriptors and all 12 request hashes, matched the
exact original plan hash, and validated the actual eight live receipts and
complete production journal with missing/corrupt active catalogs. No inference
or journal writes; the temporary verification step was removed. After the
protocol/profile separation, [read-only verification run 48757988541](https://github.com/getDimaMal/yggdrasil/actions/runs/48757988541)
again reconstructed 35 descriptors and 12 exact historical request hashes,
matched the original approved-plan hash, and verified the complete pinned
journal history and all eight actual live receipts, including their original
result bundle hash. Verification also succeeded with all three active JSON
configurations missing and then corrupt in a disposable export. No inference,
remote journal writes or canonical changes occurred. The diagnostic workflow
step was removed, restoring the original workflow blob. The previous
workflow identifier, receipt markers,
serialization, request hashes, approved-plan binding and journal format
remain stable. A new real run requires a separately reviewed workflow,
authorization, policy and versioned research plan.

Offline tests and the release manifest verify the exported snapshot without
requiring Git history, archive refs or model APIs. The additional production
verification command, `PYTHONPATH=pipeline/src python pipeline/src/validate_research.py`,
runs in the existing standalone knowledge-pipeline verification workflow.
It checks task identity and coverage, historical configuration, preparation
and request/payload hash bindings, historical decisions and token counts,
comparison labels, scientific assessment, recomputed aggregates and zero
canonical acceptance. This is a semantic cross-check of stored records,
not fresh source reconstruction or independent verification of remote receipts.
The unexported licensed descriptions and remote production receipts are not
available in the standalone snapshot; no network or data duplication is needed.
The pinned v0.1 manifest verifier and historical implementation remain unchanged.

### Completed pilot

[Authorized run 48576252805](https://github.com/getDimaMal/yggdrasil/actions/runs/48576252805)
produced eight provisional results, 13,172 reported tokens / 43,362 reserved,
no overruns, retries or missing results. The
[live result bundle](https://github.com/getDimaMal/yggdrasil/blob/798190c180532c722000e3ddfa244551ee55569a4be832625193aa3c08c7d958/result-29c5ae81d3e1a907ab4ad7453b98344991ece68a9b0b326f6d2666f8ac3a937a.json)
is retained in the protected journal with its original provenance.
[Read-only run 48580322191](https://github.com/getDimaMal/yggdrasil/actions/runs/48580322191)
verified the journal, bundle, 35 pinned CC BY descriptors and primary descriptions.
The comparison covers 12 judgments, four relation disagreements and three
grade disagreements. All four pairs subsequently received provisional source
review; two majority labels disagree with that review and one proposed
relation matches no validator. The review was unblinded and not human-certified;
the tiny cohort is not an accuracy estimate. No new graph decisions were accepted.
Billing and actual account limits were not independently verified. Historical
scientific and technical records are separate from current execution authority.

Provider catalog and generic HTTP transport tests use offline `.example` fixtures
with independently pinned fixture files, not current provider IDs or endpoints.
The deployment catalog is checked against its real reviewed pin and structural
contracts without assuming a fixed provider/model set. Historical WA/VA tests
use the frozen cohort and an isolated fixture allowlist for fake-curl rehearsals;
this never changes production authorization or credentials. A reviewed catalog
replacement must not change historical receipts or require rewriting generic tests.

New owner approval records use `"schema": "owner-approval", "version": 1`.
The exact historical `yggdrasil-ygg046-owner-approval-v1` representation is
handled by the historical decoder in config/loaders.py and the read-only
research replay helper, not the current authorization service. Replay retains
the original approval hash and validates the decoded fields at the archived
time. Current authorization accepts only the versioned neutral contract.
Other historical schema contracts are unchanged.

The explicit full source reconstruction workflow also reconstructs historical
request identities, exercises isolated fake-transport publication, and reads
the actual historical journal and bundle with a read-only store. No model calls,
production writes, new activation, or canonical changes are performed.

Current execution results use one strict `execution-results` schema with integer
`version: 1`. The mode remains mandatory: `offline_mock`,
`academic_offline_rehearsal`, or `academic_live`; sharing an envelope does not
make their validation or publication permissions interchangeable. The current
GitHub receipt transport uses the neutral `AUDITOR-LIVE-RECEIPT` marker, with
canonical JSON, bounded chunks and hash checks in the GitHub adapter. Legacy
result envelopes are decoded only by historical readback, after verification
of the original receipt/bundle hashes. Legacy envelopes and log markers cannot
be used for new live publication. Archived bytes and recorded hashes are not
rewritten.
