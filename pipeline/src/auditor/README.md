# Auditor

The auditor performs scientific review and bounded execution for the [Knowledge Pipeline](../../README.md). The current method is [academic alignment v2](protocols/academic_alignment.json): compare ordered requirements in context and produce provisional, evidence-linked decisions. Agreement between models does not establish scientific truth or change the canonical graph.

## Architecture

A modular monolith with explicit composition:

| Path | Responsibility |
|---|---|
| `models/` | Pure contracts, validation, identities, wire and journal state |
| `manifests.py` | Load and verify pinned inputs and infrastructure |
| `protocols/` | Scientific payload, decisions, evidence and comparison |
| `adapters/` | GitHub observations, bounded transport and source acquisition |
| `services/` | Experiment preparation, planning, authorization, execution, owner transitions and publication |
| `storage/` | Append-only Git journal and local SQLite attempt ledger |
| `controllers/` | Composition, owner commands and runner entry point |
| `tests/` | Shared fixtures and cross-component tests; unit tests are co-located |

Models and protocols are pure. Services receive dependencies explicitly; storage uses injected checks. Scientific code does not select frameworks, experiments, providers or deployment paths. Production does not import tests, perform application I/O during import or introduce dependency cycles.

The current implementation supports one pinned source export/version and one provider with an ordered cohort of distinct models. General cross-source acquisition, multi-provider orchestration and independent scientific benchmarking are outside the pilot.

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
2. Provision a distinct protected journal ref with an empty state and immutable profile marker; pin its genesis.
3. Freeze the infrastructure companion and independently review its digest, workflow and exact code revision.
4. Verify reconstruction and offline rehearsal; review current rights, account limits and protected environment before requesting live approval.

Profile, protocol and rights documents use SHA-256 Git blob digests (including the blob header); task and infrastructure documents use raw SHA-256. Paths are canonical and repository-relative under `data/`; historical paths resolve through the [data manifest](../../../data/manifest.json), without modifying the pinned documents or replacing independent trust anchors. Duplicate keys, unexpected fields, escaping paths and mismatched pins are rejected. The journal ref must be distinct from the execution branch and in the reviewed repository.

### Composition

- `compose_experiment(profile_path=..., expected_blob=..., repository_root=..., method=...)`
- `compose_context(deployment=..., reviewed_revision=...)` takes an `ExecutionTrust` with the absolute infrastructure path, infrastructure digest, profile blob and credential reference.
- `services.owner.compose_journal(configuration=..., experiment=..., context=...)` binds the journal to the reviewed context.
- `OwnerController` delegates to `OwnerService`; `controllers.runner.main(experiment=..., context=...)` requires explicit inputs.

Admission re-resolves pinned inputs and checks resolved values. Do not derive trust anchors from activation metadata or the event itself. These are consistency checks inside trusted code; they do not authenticate an arbitrary caller or protect against malicious workflow code.

## Contracts

| Schema | Version |
|---|---:|
| `scientific-protocol` | 2 |
| `source-rights-v1` | name-versioned |
| `experiment-profile` | 3 |
| `experiment-preparation` | 2 |
| `experiment-infrastructure` | 2 |
| `owner-approval` | 2 |
| `batch-plan` | 1 |
| `reservation-journal` | 2 |
| `execution-results` | 2 |

Current execution accepts the current contracts, not historical pilot formats. The pinned v0.1 protocol and task generator remain historical release inputs. Use [task preparation](../../README.md#prepare-current-alignment-tasks) for new left/right tasks.

Request identity binds protocol, scope, task, source, task bytes, payload, validator, provider, model and exact request hash. Preparation is task-major/validator-minor; plan attempts are sorted by request digest. Canonical JSON uses UTF-8, sorted keys and no NaN.

Wire selection is explicit, independent of provider identity:

- `chat-completions-reasoning-v1`: reviewed reasoning effort; provider quota, privacy and cost require external review.
- `chat-completions-zero-cost-v1`: no reasoning effort or fallback; zero price and reported zero cost; academic requests require privacy controls.

Public-training opt-in is rejected. Mock, rehearsal and live result modes are distinct. Live receipts are framed as numbered base64 chunks with a digest (`AUDITOR-LIVE-RECEIPT`); the owner attaches independently observed run/job provenance. A digest alone does not authenticate origin.

## Execution lifecycle

No active experiment is authorized. The following is the supported service path, not a launch command.

1. **Approve:** owner reviews current rights, account, model availability, free quota, exclusive account window and publication permission. Approval binds the exact revision, profile, budget and expiry.
2. **Reserve:** `OwnerService.reserve` atomically appends the full approved plan before activation.
3. **Activate:** a first owner push adds only canonical activation metadata to the reviewed parent. The protected environment requires owner approval. Credential-free checks verify the revision, plan and reservation.
4. **Claim:** runner verifies admission, reconstructs the exact requests, emits `AUDITOR-CLAIM-READY` and waits within the reviewed bound. Owner independently observes the exact run/job and publishes a one-use claim; runner verifies the durable transition and head before reading the key.
5. **Execute:** sequential requests; `AttemptLedger` reserves each attempt before transport. Stop on failure, uncertain outcome, overrun or inadequate time. No automatic retry or fallback.
6. **Finalize:** `OwnerService.finalize` validates observed provenance, receipt, identities, evidence, accounting and timestamps, then publishes pointer and bundle atomically. Verify the journal after publication.

GitJournal checks the pinned genesis and every subsequent single-parent append-only transition using compare-and-swap updates. Only one batch may be open in a journal. Genesis ancestry before the pin is not journal history. SQLite is local attempt storage, not a cross-run journal.

A claimed batch without a valid receipt can close at expiry, or earlier as `unknown_outcome` after independently observing its exact run and job in recognized terminal states. The closure preserves all reservations and original claim. Unknown usage is not zero usage. Never reset a journal, reuse a consumed claim or repeat an ambiguous request/write. Inspect existing history instead.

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

See [policy models](models/experiment.py), [runtime policy](models/infrastructure.py), [manifest reader](manifests.py) and [transport](adapters/transport.py) for exact validation and other input bounds. Reservations use conservative request bytes + output cap + reviewed margin; they are not tokenizer measurements. Review available minute/day quota externally. Preparation and runner checks enforce the time window using a maximum 70 s attempt bound plus spacing; completion must precede expiry.

Curl 8.4+ is required. HTTPS, TLS 1.2 minimum, bounded private files; no redirects, retries, proxies or automatic decompression. Diagnostic markers and allowlisted error codes do not expose raw exception text. Activation/event readers are bounded and reject symlinks.

Publish only normalized provisional decisions and safe metadata with source attribution, never raw prompts/responses or secrets. Offline fixtures are local-only and cannot serve as live evidence. The ordinary store rejects rehearsal results. No paid fallback, automatic acceptance or canonical graph changes.

## Testing

From the repository root, with Python 3.12 and Git supporting SHA-256:

```sh
PYTHONPATH=pipeline/src:pipeline/tests python -m unittest test_auditor -v
PYTHONPATH=pipeline/src python -m unittest auditor.models.tests.test_journal -v
```

Mirror production module names with `test_<module>.py`, use `Test<ClassName>` or `Test<FunctionName>`, and describe behavior in test names. Central architecture, integration and reproducibility suites are exceptions. Prefer real Git/SQLite and production services with isolated source, clock, HTTP and GitHub dependencies. Shared helpers live in `tests/`.

The ordinary test suite is independent of experiment activation. The [pipeline CI](../../../.github/workflows/knowledge-release-v01.yml) separately rejects activation metadata in merge/release candidates. [Candidate validation](../validate_alignment.py) checks explicit pins without accessing the journal or granting authority.

For separate approved network-enabled reconstruction and isolated rehearsal:

```sh
PYTHONPATH=pipeline/src python -m auditor.tests.readiness_cli --verify-profile "$profile_path" "$profile_blob"
```

This verifies exact pinned requests and runs fake-transport scenarios. No provider requests, production journal writes or execution authority. Full dataset reconstruction is a separate [pipeline operation](../../README.md#reconstruct-network).

## Evidence and history

The reviewed WA/VA mathematics v2 profiles are in [study experiments](../../../data/studies/wa-va-math/experiments/). Batch 01 closed with unknown outcome; Batch 02 finalized 12 provisional decisions from three models. Both protected journals retain their full histories and reservations. The [pilot workflow](../../../.github/workflows/wa-va-math-v2.yml) is pinned to the completed Batch 02 profile and specific review branch; it is not a reusable launch configuration. A future experiment needs new reviewed pins and a fresh approval, not replay of the consumed activation.

[PR #6](https://github.com/getDimaMal/yggdrasil/pull/6) links the exact revisions, experiment results, test evidence and scientific limitations. [Release manifest](../../../data/manifest.json) · [Archived pilot history](https://github.com/getDimaMal/yggdrasil/tree/archive/ygg-046-pilot-history) · [Earlier documentation](https://github.com/getDimaMal/yggdrasil/blob/3f8915364045cc90e40a2e52d2fea0a5e1102e2da5934753e916149e933d2b1c/pipeline/src/auditor/README.md).
