# Auditor

Domain of the [Knowledge Pipeline](../../README.md) for bounded scientific review, execution and evidence verification. Currently supports the reviewed academic alignment experiment, not a general execution engine.

## Architecture

Domain-oriented modular monolith; MVC with necessary services, storage, adapters and protocols.

| Subsystem | Responsibility |
|---|---|
| `models/` | Pure catalog, request, receipt, journal, experiment, infrastructure, context, approval, integrity and wire contracts |
| `manifests.py` | Reviewed current-format configuration |
| `protocols/` | Pure scientific methods |
| `adapters/` | External providers, GitHub and Learning Commons |
| `storage/` | Git journal and SQLite accounting |
| `services/` | Preparation, planning, authorization, execution, publication and verification |
| `controllers/` | Composition and public operations |
| `tests/` | Cross-component tests and shared fixtures |

Models and protocols are pure; infrastructure depends on models/manifests as appropriate, services orchestrate, controllers compose. No dependency cycles or import-time application I/O. Tests are colocated; shared fixtures and integration rehearsals live directly under tests/ (no separate support hierarchy). No unnecessary package markers. Architecture tests enforce dependency directions.

## Configuration and entry points

Provider endpoints, model names, credential references, wire protocols and validators come only from the pinned experiment manifest. No active provider/model catalog or deployment JSON lives inside the auditor. No active journal configuration exists: the retired development journal is not a dependency of the first release. Offline tests generate independent synthetic profiles and storage metadata in temporary directories, using local Git repositories. The final experiment will supply its own infrastructure manifest. Freeze the experiment profile first, create its profile-bound journal genesis second, then pin the companion containing the profile digest, workflow and journal coordinates. No profile-to-infrastructure hash reference is needed, avoiding a circular digest. Shared source/method files stay independently pinned; the companion is not a second catalog.

`compose_experiment(profile_path=..., expected_blob=..., repository_root=..., method=...)` receives externally selected inputs. Owner/runner controllers require an explicit experiment and independently reviewed execution context. The caller supplies ExecutionTrust (explicit infrastructure manifest path, independent infrastructure/profile pins and one credential reference); the auditor has no default deployment pins. `compose_context(deployment=..., reviewed_revision=...)` reads workflow identity and journal storage from that exact infrastructure manifest. Owner and runner reject independently modified workflow, storage or runtime settings. The infrastructure `runtime` section explicitly sets `claim_wait_seconds` and `claim_poll_seconds`; both are validated against hard safety ceilings. Claim polling never sleeps past the remaining wait window. The same runtime manifest contains `transport.connect_timeout_seconds` and `transport.request_timeout_seconds`; the wire adapter and execution deadline guard use the same typed transport policy. Profile preparation uses the conservative maximum attempt duration (including version check and process-exit grace), so tighter infrastructure settings cannot invalidate a prepared time budget. These anchors must be supplied by independently protected composition, never inferred from an editable activation. The exact manifest validator is passed to the bounded transport. No experiment registry or default selection in the auditor. Composition is not authorization. One experiment profile contract pins inputs and preparation independently of results. The profile contains its provider/model catalog and one explicit ordered list of validators; no external validator snapshot or duplicate cohort definition is supported. Provider wire protocols are explicit. The loader accepts only the current profile format; completed outcomes are not profile inputs. Live execution remains disabled until a separately reviewed execution path is available. The source adapter still delegates to the existing Learning Commons reader.

## Contracts

- Scientific protocol: `scientific-protocol`, version 1, specifies the method identifier, instructions, response schema and payload semantics; it has no provider, model, selected task, quota or launch parameters. The source-rights record documents source evidence and cannot authorize execution. The profile binds these independently pinned inputs to its execution specification.

- Approval metadata: `owner-approval`, version 2 is the only supported contract; it binds the exact profile Git blob digest and reviewed revision. Unsupported versions are rejected. Valid metadata alone is not an execution grant. Every live execution requires a separately reviewed, profile-bound journal.
- Journal: `reservation-journal`, version 2; unsupported schemas are rejected even in read-only mode. Execution requires an independently pinned `experiment-infrastructure` companion manifest, a root genesis with an immutable `profile.json` marker containing the exact profile blob digest, exact prepared request identities and an explicit workflow identity. The marker is verified at every snapshot. Existing archived bytes are unchanged.
- Wire protocols select reviewed request/response semantics independently of provider ID.
- Results: `execution-results`, version 2 is the only supported contract, with distinct validation for `mock`, `rehearsal` and `live`. Live receipts require explicit workflow identity and observed claim/job continuity; no retired envelope or unobserved provenance is accepted.
- Receipt framing: `AUDITOR-LIVE-RECEIPT` in the GitHub adapter.
- Unreleased trial formats are not supported. Previous trial evidence remains available in Git history.

## Current internal contract versions

| Contract | Version |
|---|---|
| `experiment-profile` | 3 |
| `experiment-preparation` | 2 |
| `experiment-infrastructure` | 2 |
| `batch-plan` | 1 |
| `reservation-journal` | 2 |
| `execution-results` | 2 |
| `owner-approval` | 2 (unchanged, binds the exact profile) |

Only these current internal formats are supported. Profile validator order is authoritative;
preparation independently binds experiment, source, ordered task/validator requests and
their exact coverage. Journal and ledger digests bind the canonical batch plan bytes.
No historical journal is migrated or re-pinned. Source rights and scientific protocol
documents keep their original contracts.

## Execution safety

No active live launch configuration. Never reuse the retired workflow or consumed approval.

- Require a new reviewed plan, exact revision, rights, model availability, confirmed free quota and explicit owner approval. Paid budget zero; no fallback, retries or quota bypass.
- Verify protected infrastructure and pinned destinations; no runner write credentials, secrets in arguments/logs or inherited API keys. Read the key only after preflight and claim verification.
- Reserve before execution; bind a single-use claim to the exact observed first owner push. CAS/readback, one open batch, reviewed limits and spacing, fail closed on expiry, overrun or uncertain outcome.
- Finalize against the exact successful run/job, with normalized receipts, provenance, usage and digest checks; atomic pointer/bundle publication. Closures are terminal, retain reservations, and claimed abandoned batches may close only after expiry.
- No raw prompt/response publication or automatic canonical acceptance. Do not delete or reinitialize the retired development journal or the archive ref `archive/ygg-046-pilot-history`. Neither grants authority for new execution.

## Testing

```sh
PYTHONPATH=pipeline/src:pipeline/tests python -m unittest test_auditor -v
# Network-enabled current-profile reconstruction and isolated rehearsal, no inference:
# Supply an explicitly reviewed current-format profile and its expected Git blob digest.
PYTHONPATH=pipeline/src python -m auditor.tests.readiness_cli --verify-profile "$profile_path" "$profile_blob"
```

Ordinary tests are offline; the [full CI verification](../../../.github/workflows/knowledge-release-v01.yml) reconstructs the seven source-derived datasets without reading retired remote journals. The local rehearsal CLI requires an explicit current-format profile and does not grant live authority.

## Evidence

[Data manifest](../../../data/manifest.json) · [Archived development trials](https://github.com/getDimaMal/yggdrasil/tree/archive/ygg-046-pre-cleanup) · [Full verification](https://github.com/getDimaMal/yggdrasil/actions/runs/48774109877).

[Detailed previous documentation](https://github.com/getDimaMal/yggdrasil/blob/2ae4fba3cdbe6e26b5bb31e810cf1f06621a421ab0dec119ab8ced3ecd06c161/pipeline/src/auditor/README.md), including execution constraints and historical evidence links. Preserve historical records separately from current instructions.

The infrastructure manifest also specifies `runtime.checkout_git_timeout_seconds` for checkout inspection and `storage.git_timeout_seconds` for journal Git operations. Both are required and bounded by code-level safety ceilings.

The experiment `execution_policy` requires `max_request_bytes`, `max_response_bytes` and `max_result_bytes`. These profile limits apply to request preparation and planning, bounded HTTP transport, response normalization and result validation (including observed provenance). They cannot exceed the absolute parser and resource safety ceilings in code.

Each validator explicitly specifies `reasoning_effort` (`low`, `medium`, `high` for the reasoning wire contract, `null` for the zero-cost wire contract). The exact provider/model combination must be reviewed before a live experiment. Maximum batch size and minimum spacing are hard safety limits shared by the planner, journal and profile validation; the actual request count and spacing remain explicit profile settings.

Execution admission re-resolves the pinned profile manifest and its pinned source-rights, method and task bytes in memory, then compares the complete resolved profile. Merely copying the old profile digest onto a changed policy or endpoint is not sufficient. This guards against inconsistent composition, not arbitrary malicious code inside the trusted process.

Journal publication validates the complete newly constructed candidate tree (including exact receipt binding) locally before the compare-and-swap push, and verifies the remote head and state again after publication. Invalid candidate trees never reach the protected ref.

Low-level rehearsal reservation/claim operations are local-only; remote transitions require the reviewed OwnerService path. Activation and event readers enforce bounded reads and reject symlink inputs before parsing.
