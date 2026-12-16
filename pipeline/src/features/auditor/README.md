# Auditor

The auditor performs scientific review and bounded experiment execution. The current method is [academic alignment v2](protocols/academic_alignment.json): compare ordered requirements in context and produce provisional, evidence-linked decisions. Agreement between models does not establish scientific truth or change the canonical graph.

## Architecture

A modular monolith with explicit composition. Pipeline composition supplies a repository-bound `FileService` to Auditor's experiment inventory; Auditor does not import Sources or Pipeline implementation.

| Path | Responsibility |
|---|---|
| `auditor_utils.py` | Shared Auditor serialization, hashing and validation utilities; preserves canonical request bytes |
| `models/` | Pure shared contracts: experiment, catalog, infrastructure and trust, requests, receipts and wire |
| `experiment/` | Pinned input and infrastructure readers, experiment preparation, planning, authorization and transitional source acquisition |
| `protocols/` | Scientific payload, decisions, evidence and comparison |
| `execution/` | Bounded transport, local attempt ledger, runner admission, GitHub observations and receipt publication |
| `auditor_service.py` | Internal composition and owner-side lifecycle orchestration |
| `journal/` | Pure reservation journal model and append-only Git storage with injected checks |
| `../../pipeline_composition.py`, `../../runner_controller.py` | Pipeline composition and protected runner entry point |
| `tests/` | Shared feature fixtures and reproducibility tests; unit tests are co-located |

Start with `auditor_service.py` for lifecycle commands, `journal/journal_model.py` for legal state transitions and `execution/execution_runner_service.py` for the independent runner. The service module binds dependencies and orchestrates lifecycle commands; journal invariants remain in the journal model. Shared infrastructure and trust types live together in `models/infrastructure_model.py`.

Models and protocols are pure. `ExperimentService` receives the scientific method and source operations explicitly; `ExperimentManifestService` receives an `ExperimentInventoryService` from composition for registered paths and historical aliases. The inventory owns experiment manifests and artifact verification, delegating low-level filesystem access to `core.files.FileService`. `LearningCommonsAdapter` is a transitional source-specific reader for reconstruction of the existing pinned experiments; it accepts an injected opener. It is not a permanent scientific Auditor responsibility. The current reader and verification safeguards remain required by the existing experiment contracts. Storage uses injected checks. Scientific code does not select frameworks, experiments, providers or deployment paths. Production does not import tests, perform application I/O during import or introduce dependency cycles.

The current implementation supports one pinned source export/version and one provider with an ordered cohort of distinct models. General cross-source acquisition, multi-provider orchestration and independent scientific benchmarking are not supported by the current implementation.

The scientific protocol template lives alongside its implementation in `protocols/academic_alignment.json`. Owner commands use Pipeline composition; runner and reconstruction use their respective module entry points. Historical reviewed revisions retain their original code and paths.

## Manifests and independent trust

| Document | Responsibility |
|---|---|
| Scientific protocol | Method, prompt, payload and response schema |
| Source-rights evidence | Source, license, attribution and reviewed input digests |
| Experiment profile | Explicit scope, pinned inputs, model catalog, ordered validators, execution policy and prepared requests |
| Infrastructure companion | Profile binding, workflow identity, journal coordinates and runtime policy |
| Owner approval | Reviewed revision, exact profile, rights/account/environment references, resource allocation and expiry |

Keep these documents independent. No profile or infrastructure document grants live authority.

For a new experiment:

1. Prepare and freeze the reviewed tasks, protocol, rights and complete request set in a new profile.
2. Prepare a single protected flat `experiment/<experiment-id>` branch from dev; its suffix must equal the owning experiment ID. Place the profile, infrastructure companion and empty `reservations.json` in the owning experiment directory.
3. Freeze and independently review the exact revision (also the journal genesis), profile blob, infrastructure digest and workflow. The infrastructure document does not contain its own commit hash.
4. Verify reconstruction and offline rehearsal; review current rights, account limits and protected environment before requesting live approval.

Profile, protocol and rights documents use SHA-256 Git blob digests (including the blob header); task and infrastructure documents use raw SHA-256. Input paths are canonical and repository-relative under `data/`. The manifest reader supports registered historical aliases without modifying pinned documents or replacing independent trust anchors. Duplicate keys, unexpected fields, escaping paths and mismatched pins are rejected. Infrastructure v3 derives the journal remote and ref from the workflow identity and genesis from the externally reviewed revision. Only infrastructure v3 is supported by the current implementation.

### Composition

- `pipeline_composition.compose_experiment(profile_path=..., expected_blob=..., repository_root=..., method=...)`
- `pipeline_composition.compose_context(deployment=..., reviewed_revision=...)` takes an `ExecutionTrust` with the absolute infrastructure path, infrastructure digest, profile blob and credential reference.
- `pipeline_composition.compose_active_experiment(repository_root=..., deployment=..., reviewed_revision=..., method=...)` derives the active profile path from the independently pinned infrastructure. The offline candidate CLI `pipeline/src/validate_alignment.py` uses the same composition; it takes `--infrastructure`, `--infrastructure-sha256`, `--profile-blob`, `--credential-ref` and `--revision`, without a separate profile path.
- `pipeline_composition.compose_journal(experiment=..., context=...)` binds the journal to the reviewed context.
- `pipeline_composition.compose_auditor(store, experiment=..., context=...)` constructs `AuditorService` with shared planning and authorization instances and independently reviewed journal checks. Callers use the returned service directly. Nested functional services do not import the Auditor or Pipeline implementation.
- `pipeline_composition.compose_runner(experiment)` constructs `ExecutionRunnerService` with shared planning, authorization and execution dependencies, including profile checks and journal composition. The protected workflow invokes `python -m runner_controller` with the reviewed command.
- Execution owns the local ledger, transport and receipt processing. Its journal plan validator and observation rules are injected from the common Auditor composition; execution does not import experiment or journal implementations.

Admission re-resolves pinned inputs and checks resolved values. Do not derive trust anchors from activation metadata or the event itself. These are consistency checks inside trusted code; they do not authenticate an arbitrary caller or protect against malicious workflow code.

## Contracts

| Schema | Version |
|---|---:|
| `scientific-protocol` | 2 |
| `source-rights-v1` | name-versioned |
| `experiment-profile` | 3 |
| `experiment-preparation` | 2 |
| `experiment-infrastructure` | 3 |
| `owner-approval` | 2 |
| `batch-plan` | 1 |
| `reservation-journal` | 2 |
| `execution-results` | 2 |

Execution accepts only the supported contract versions. New task packets must conform to the selected scientific protocol.

Request identity binds protocol, scope, task, source, task bytes, payload, validator, provider, model and exact request hash. Preparation is task-major/validator-minor; plan attempts are sorted by request digest. Canonical JSON uses UTF-8, sorted keys and no NaN.

Wire selection is explicit, independent of provider identity:

- `chat-completions-reasoning-v1`: reviewed reasoning effort; provider quota, privacy and cost require external review.
- `chat-completions-zero-cost-v1`: no reasoning effort or fallback; zero price and reported zero cost; academic requests require privacy controls.

Public-training opt-in is rejected. Mock, rehearsal and live result modes are distinct. Live receipts are framed as numbered base64 chunks with a digest (`AUDITOR-LIVE-RECEIPT`); the owner attaches independently observed run/job provenance. A digest alone does not authenticate origin.

## Execution lifecycle

The journal is the authoritative lifecycle model. `JournalState` is derived from validated
journal snapshots, the activation marker and the verified final inventory; it is not an
extra persisted field. Preparation and planning precede reservation and do not create
durable execution authority.

| Derived state | Allowed next lifecycle operation |
| --- | --- |
| Unreserved | Reserve the independently approved plan |
| Reserved | Activate or explicitly close |
| Activated | Claim the exact reviewed run or close |
| Claimed | Record verified results or close under the existing observation/expiry rules |
| Result recorded / Closed | Finalize the terminal inventory |
| Finalized | None |

`journal_model.py` owns the pure batch transition rules and state projection. It constructs result transitions from verified pointers; publication validates receipt contents and provenance without depending on planning.
`JournalStorage` verifies Git ancestry, exact tree changes, activation, result and
finalization evidence, then publishes using CAS. State labels alone never grant permission.
The journal schema and protected inputs remain unchanged. The local attempt ledger retains
its separate pending/reserved/finished state and never grants global execution authority.

Live execution requires fresh experiment-specific authorization. The following is the supported service path, not a launch command. A completed experiment configuration or consumed activation is not reusable execution authority.

1. **Approve:** owner reviews current rights, account, model availability, free quota, exclusive account window and publication permission. Approval binds the exact revision, profile, budget and expiry.
2. **Reserve:** `AuditorService.reserve` atomically appends the full approved plan before activation.
3. **Activate:** `AuditorService.activate` adds only canonical activation metadata to the reservation commit via CAS. The protected environment requires owner approval. Credential-free checks verify the revision, plan and reservation.
4. **Claim:** runner verifies admission, reconstructs the exact requests, emits `AUDITOR-CLAIM-READY` and waits within the reviewed bound. Owner independently observes the exact run/job and publishes a one-use claim; runner verifies the durable transition and head before reading the key.
5. **Execute:** sequential requests; `AttemptLedgerStorage` reserves each attempt before transport. Stop on failure, uncertain outcome, overrun or inadequate time. No automatic retry or fallback.
6. **Record result:** `AuditorService.record_result` validates observed provenance, receipt, identities, evidence, accounting and timestamps, then publishes pointer and bundle atomically.
7. **Finalize inventory:** `AuditorService.finalize_inventory` requires a terminal journal and explicit publication approval. It registers the existing owning files, retains authorization as evidence, removes the active marker, and publishes the local manifest in one CAS commit. For a closed unactivated reservation, supply the original approval for validation at reservation time. The finalized branch cannot accept further transitions.

JournalStorage checks the pinned genesis and every subsequent single-parent transition using compare-and-swap updates. The reviewed tree is immutable except for phase-specific paths. Claim must directly follow activation, which must directly follow reservation. The current profile permits one complete batch per experiment; reservations are never reset. Genesis ancestry before the pin is not journal history. SQLite is local attempt storage, not a cross-run journal. Terminal publication retains the activation until inventory finalization. Active reads and writes reject an experiment ID already retained in dev. The owner must serialize experiment merges and branch creation; Git CAS is on the experiment ref, not a transaction spanning dev and the experiment ref. The experiment workflow is fail-closed until separately configured and approved by the owner. No live calls are authorized by repository verification.

A claimed batch without a valid receipt can close at expiry, or earlier as `unknown_outcome` after independently observing its exact run and job in recognized terminal states. The closure preserves all reservations and original claim. Unknown usage is not zero usage. Never reset a journal, reuse a consumed claim or repeat an ambiguous request/write. Inspect existing history instead.


### Protected workflow deployment

The [Auditor execution workflow](../../../../.github/workflows/auditor-execution.yml) is triggered only by a first-attempt owner push adding the activation marker to a flat `experiment/*` ref. Ordinary CI remains offline. The `ai-auditor` Environment must restrict deployments to the experiment branch group, require owner approval and deny unauthorized bypass. Before any separately approved live experiment, independently configure these Environment variables:

| Variable | Required value |
|---|---|
| `AUDITOR_LIVE_ENABLED` | `true` only for an explicitly authorized experiment; otherwise unset |
| `AUDITOR_EXPERIMENT_DIRECTORY` | Exact owning directory; experiment ref is derived from its ID |
| `AUDITOR_REVIEWED_REVISION` | Reviewed genesis (R), not reservation or activation SHA |
| `AUDITOR_PROFILE_BLOB` | Independently reviewed profile Git blob |
| `AUDITOR_INFRASTRUCTURE_SHA256` | Independently reviewed infrastructure raw digest |

The infrastructure must identify the actual registered workflow ID, path, name and job. The current workflow injects only the existing `GROQ_API_KEY` secret; the profile must select that credential reference. Review protected Environment settings and the exact code revision outside the activation file. Credential-free preflight verifies the durable reservation and actual activation before the secret-bearing step. The runner repeats admission and reads the key only after the independently observed claim. Keep these variables only in the protected Environment; verify no same-name repository or organization defaults. Clear the live-enable flag and pins after use. This deployment contract is not permission to run a model.

## Execution safety

The reviewed workflow and protected refs are trust boundaries; the owner retains write authority. The runner receives no named API/GitHub credentials in its process environment. After claim verification it reads the provider key from stdin and supplies it to curl through stdin configuration, not argv or child environment.

Current hard bounds (not default deployment quotas):

| Limit | Bound |
|---|---|
| Attempts | 1–12 per batch |
| Inter-attempt spacing | At least 61 s after completion |
| Output | 1–32,768 tokens per validator |
| Request / response / result | 6,000 / 1,000,000 / 100,000 bytes max |
| Claim wait / poll | 150 / 30 s max; poll ≤ wait |
| Connect / request | 10 / 60 s max; connect ≤ request |
| Checkout / journal Git | 30 / 45 s max |
| Paid budget | Exactly zero |

See [policy models](models/experiment_model.py), [runtime policy](models/infrastructure_model.py), [manifest reader](experiment/experiment_manifest_service.py) and [transport](execution/execution_transport_adapter.py) for exact validation and other input bounds. Reservations use conservative request bytes + output cap + reviewed margin; they are not tokenizer measurements. Review available minute/day quota externally. Preparation and runner checks enforce the time window using a maximum 70 s attempt bound plus spacing; completion must precede expiry.

Curl 8.4+ is required. HTTPS, TLS 1.2 minimum, bounded private files; no redirects, retries, proxies or automatic decompression. Diagnostic markers and allowlisted error codes do not expose raw exception text. Activation/event readers are bounded and reject symlinks.

Publish only normalized provisional decisions and safe metadata with source attribution, never raw prompts/responses or secrets. Offline fixtures are local-only and cannot serve as live evidence. The ordinary store rejects rehearsal results. No paid fallback, automatic acceptance or canonical graph changes.

## Testing

From the repository root, with the [Python environment](../../../../README.md#python-environment) active and Git supporting SHA-256:

```sh
python -m pytest pipeline/src/features/auditor
python -m pytest pipeline/src/features/auditor/journal/tests/test_journal_model.py
```

Mirror production module names with `test_<module>.py` and describe behavior in test names. Use native pytest functions, assertions, fixtures and parametrization as described in the [repository guidelines](../../../../AGENTS.md). Use native subtests for dynamically generated cases; retain class grouping only for cohesive shared setup and helper operations. Central architecture, integration and reproducibility suites are exceptions. Prefer real Git/SQLite and production services with isolated source, clock, HTTP and GitHub dependencies. Shared feature fixtures live in `tests/`; cross-feature readiness and rehearsal live in `pipeline/tests/`.

The ordinary test suite is independent of experiment activation. Candidate validation checks explicit pins without accessing the journal or granting authority. Finalized v3 inventories are verified offline through `verify_finalized_experiment`, including authorization, journal and result bindings. Retained commit IDs are provenance, not proof of deleted Git history. Reuse shared inputs through their existing registered paths; all new experiment-owned artifacts must be registered by the local inventory. Active composition admits only exact independently pinned inputs within the new unfinalized owning directory plus existing registered shared inputs; it does not register them early or grant execution authority.

For separate approved network-enabled reconstruction and isolated rehearsal:

```sh
PYTHONPATH=pipeline/src python -m pipeline.tests.readiness_cli --experiment-id "$experiment_id"
```

Select a unique registered experiment directory ID. The command verifies its inventory and exact pinned requests, runs fake-transport scenarios, and checks that registered evidence is unchanged. No provider requests, production journal writes or execution authority.
