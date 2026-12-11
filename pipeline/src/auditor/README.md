# Auditor

The auditor is the scientific review and bounded execution domain of the
[Knowledge Pipeline](../../README.md). Its current scientific method is academic
alignment v2. Its execution infrastructure is deliberately not tied to WA/VA,
a provider, a model or a default experiment. It does not automatically accept
scientific relations or modify the canonical graph.

**Current status:** the retired development pilot is historical. The active tree
contains a metadata-only alignment v2 candidate and a guarded workflow, not an
authorized live deployment. Local tests are not execution authorization. Account,
protected environment and reviewed workflow pins require independent owner review.

## Architecture

A domain-oriented modular monolith with explicit composition boundaries:

| Path | Responsibility |
|---|---|
| `models/` | Pure catalog, experiment, infrastructure, context, approval, requests, receipts, wire, integrity and journal state contracts |
| `manifests.py` | Read and independently verify pinned profile and infrastructure documents |
| `protocols/academic_alignment.py` | Pure scientific payload, evidence, decision validation and comparison |
| `adapters/github.py` | Checkout/event reads, workflow observations and receipt framing |
| `adapters/transport.py` | Bounded HTTPS transport for an explicitly approved validator |
| `adapters/learning_commons.py` | Bounded source acquisition and metadata verification via the existing source reader |
| `services/experiment.py` | Profile-bound preparation, reconstruction, identity, normalization and comparison |
| `services/planning.py` | Exact batch plans and experiment-bound journal transitions |
| `services/authorization.py` | Approval, activation, trust and claim readback checks |
| `services/execution.py` | Sequential execution, stopping rules and accounting |
| `services/owner.py`, `publication.py`, `runner.py` | Owner-side transitions, receipt verification/publication and one-shot runner orchestration |
| `storage/journal.py`, `ledger.py` | Append-only Git journal and exclusive local SQLite attempt ledger |
| `controllers/` | Explicit composition, owner commands and runner entry point |
| `tests/` and subsystem `tests/` | Shared fixtures, integration, reproducibility and mirrored unit tests |

Models and protocols have no application I/O; neither selects a deployment.
Services receive the experiment and reviewed dependencies explicitly. Storage
depends on pure models and injected checks, not controllers or protocols.
Production must not import tests, perform application I/O at import time, or
introduce dependency cycles. The architecture tests enforce these boundaries.

## Manifests and independent trust

Keep scientific method, experiment profile and execution infrastructure distinct.

The current scientific document is [academic alignment v2](protocols/academic_alignment.json),
co-located with its pure Python method. This is a scientific definition, not an
experiment or infrastructure manifest.
It defines ordered `left` / `right` requirement contexts, `left_components` /
`right_components` and directional `left_broader` / `left_narrower` labels.
The protocol does not select frameworks or sources. A newly reviewed profile must
pin the exact document and neutral task bytes under its own `data/` inputs; the
current document is not a default deployment or a completed experiment.
The existing source reader/profile still binds one pinned source export/version;
cross-export acquisition and source-rights aggregation require separate review.

The historical WA/VA protocol v1 and its pinned release task generator remain
unchanged for v0.1 reconstruction. The current auditor rejects the v1 scientific
document and legacy task/decision fields rather than translating them during
execution. See [new task preparation](../../README.md#prepare-current-alignment-tasks)
for explicit offline projection before a future experiment is pinned.

| Document | Contains | Does not authorize |
|---|---|---|
| Scientific protocol | Method ID, system instructions, response schema, payload semantics | Model selection, quotas, launch |
| Source-rights evidence | Source version/URL, attribution, rights and source/task digests | Provider use or execution |
| Experiment profile | Explicit experiment ID/scope, pinned inputs, catalog, ordered validator cohort, execution policy and preparation | A live run or a journal destination |
| Infrastructure companion | Profile blob, workflow identity, journal coordinates and runtime policy | Scientific results or owner approval |
| Owner approval | Exact profile and reviewed code revision, window, rights/account/environment references and allocated budget | Independent attestation of those facts |

The current profile embeds its catalog and preparation rather than referencing
an external validator snapshot or completed results. Each provider declares
`endpoint`, `credential_ref` (a secret name, not a secret) and `wire_protocol`;
each model declares `provider_id` and `model_name`. Validators specify `id`,
`model_id`, `max_output_tokens` and `reasoning_effort`. The current profile
requires exactly one provider and an ordered cohort of distinct models. Every
model in the catalog belongs to that cohort. Preparation binds experiment ID,
source digest, selected task order and the full task-major/validator-minor
request set; reservation attempts are separately sorted by request digest.

Profile paths are canonical repository-relative paths under `data/`; duplicate
JSON keys, extra/missing contract fields, escaping paths and mismatched pins
are rejected. Pin the profile, protocol and source-rights bytes by SHA-256 Git
blob digest; pin task bytes by raw SHA-256. These hashes are different: the blob
digest includes the Git blob header. The infrastructure companion is pinned by
raw SHA-256, independently supplied by the caller.

Reviewed provisioning order (not a provisioning command):

1. Freeze the experiment profile and its source/method/task inputs.
2. Independently create a new profile-bound journal genesis containing
   the empty current journal and immutable `profile.json` with `profile_blob`.
3. Freeze the companion with `profile_blob`, `workflow`, `journal` and
   `runtime`. The journal must be in the same repository on a distinct ref.
4. Review the exact code revision, protected refs, workflow, provider/account
   constraints, credential reference and companion digest outside the activation.

The current candidate is in `data/reviews/wa-va-math-v2-batch-02/`.
The original `data/reviews/wa-va-math-v2/` profile and its closed journal
remain historical evidence; they are not reused for new attempts. The active workflow is
`.github/workflows/wa-va-math-v2.yml`. Ordinary candidate changes run only
offline metadata validation using `pipeline/src/validate_alignment.py`, without
an environment, secret or journal access. The execution job accepts only a first
owner push adding the exact activation file. The reviewed workflow carries the explicit
profile and infrastructure pins, outside the auditor domain. No manually
maintained Actions variables are needed. The GitHub event and checked-out
parent identify a candidate revision, not authority to execute it. Before the
secret-bearing step, the workflow verifies the exact approved plan and revision
against the independently maintained protected journal. The owner controller
must independently select the reviewed revision and pins when reserving and
claiming; never derive its trust from an activation, event or unchecked
companion. The `ai-auditor` environment requires owner approval. The subsequent
runner repeats verification and reads the key only after the actual durable
claim. The companion, workflow pins and environment approval alone do not grant
execution authority. Keep the activation absent until separate live approval.

This avoids a circular profile/infrastructure hash. No missing-state bootstrap,
archive reuse or automatic provisioning is provided by the auditor.

Public composition APIs:

- `compose_experiment(profile_path=..., expected_blob=..., repository_root=..., method=...)`
  selects an explicit profile and scientific method.
- `compose_context(deployment=..., reviewed_revision=...)` resolves the
  independently pinned infrastructure using `ExecutionTrust` (absolute companion
  path, raw infrastructure SHA-256, profile Git blob digest and credential reference).
- `services.owner.compose_journal(configuration=..., experiment=..., context=...)`
  binds the journal to the reviewed context; `OwnerController` delegates to
  `OwnerService`. `controllers.runner.main(experiment=..., context=...)` requires
  those explicit objects; running the module without them fails closed.

Admission re-resolves the complete pinned profile in memory and compares its
resolved fields, rather than trusting a copied digest on modified configuration.
No default experiment, model catalog, credential or deployment exists. These
checks establish consistency inside the trusted process, not cryptographic
attestation of the caller or protection against arbitrary malicious code.

## Contracts

| Schema | Version | Purpose |
|---|---:|---|
| `scientific-protocol` | 2 | Current source-independent academic alignment method |
| `source-rights-v1` | name-versioned | Source evidence (unchanged) |
| `experiment-profile` | 3 | Immutable experiment inputs and policy |
| `experiment-preparation` | 2 | Exact embedded prepared request metadata |
| `experiment-infrastructure` | 2 | Independently pinned execution companion |
| `owner-approval` | 2 | Profile-bound approval metadata |
| `batch-plan` | 1 | Reviewed reservation envelope |
| `reservation-journal` | 2 | Durable batch history |
| `execution-results` | 2 | Normalized records and attempt accounting |

Current executable schemas have one supported version; no legacy decoder,
automatic migration or re-pinning of archived bytes. Schema and integer version
are validated separately (except the unchanged source-rights name-versioned
contract). The v0.1 historical scientific document remains a release evidence
object, not an accepted current execution contract.

Request identities bind `protocol_id`, `protocol_sha256`, `scope`, `task_id`,
`source_sha256`, `tasks_sha256`, `payload_sha256`, `validator_id`, `provider`,
`model` and `request_sha256`. The journal and ledger bind the exact canonical
plan via `plan_sha256`. Canonical JSON uses UTF-8, sorted keys and no NaN.
Semantic replay checks do not depend on a new activation or transport parameters.

Wire contracts are independent of provider IDs: `chat-completions-reasoning-v1`
requires an explicit low/medium/high reasoning effort;
`chat-completions-zero-cost-v1` requires null reasoning effort, disables
fallback, requests zero price and requires reported zero cost. For academic
requests the latter also requests denied data collection and zero data retention.
Provider behavior and rights still require independent review. Public-training
opt-in is rejected; synthetic scope is not academic execution.

Result modes are distinct: `mock` (synthetic only), `rehearsal` (offline
academic fixture only), `live` (reviewed, observed run). Live runner receipts use
`AUDITOR-LIVE-RECEIPT` canonical JSON framing with numbered base64 chunks and a
digest. The owner attaches independently observed run/job provenance; a hash
or a log string alone does not authenticate it. Fixture-marked decisions are
rejected by live validation.

## Execution lifecycle

The following describes the supported service path, not permission to launch.

1. The owner independently reviews rights, model availability, free quota,
   exclusive account window and publication permission. Approval binds the
   current profile, code revision and exact budget.
2. `OwnerService.reserve` builds the approved plan and atomically appends the
   complete reservation. All attempts are held before launch.
3. The activation adds only the canonical activation metadata file to the
   reviewed parent revision. Runner checks the clean checkout, first owner
   push, event, actor, workflow, job, approval, exact reconstruction and plan;
   preflight checks the transport and remaining execution window.
4. Runner creates an exclusive per-run marker and emits `AUDITOR-CLAIM-READY`.
   The owner independently obtains actual run/job records and calls
   `OwnerService.claim`; the fresh claim is tied to that reservation, run and
   observed job. Runner waits within the reviewed bound, checks the exact
   before/after transition and rechecks the head and preflight.
5. Only then does runner read the single provider key from stdin. The executor
   processes the exact ordered attempts sequentially, reserving each in
   `AttemptLedger` before sending, recording normalized metadata and stopping
   on failure, unknown outcome, overrun or inadequate remaining time.
6. The owner obtains the exact successful run/job's logs via its trusted reader.
   `OwnerService.finalize` verifies continuity, receipt coverage, order,
   evidence, accounting, timestamps and digest, then atomically publishes
   pointer and bundle. The journal validates the complete candidate tree
   before compare-and-swap push and checks head and state again after push.

The Git journal verifies the independently pinned empty genesis/profile marker
and every snapshot after it, with single-parent history and append-only
transitions. The genesis may have pre-existing Git ancestry; commits before
that exact pin are not reservation history. Never reuse a previous experiment's
journal or change the genesis to recover missing state. There can be only one open batch.
A closure is terminal and does not refund reservations; a claimed abandoned
batch can close after expiry, or earlier as unknown_outcome when the trusted
owner observes the exact claimed run and job both completed with a recognized
terminal conclusion. The normalized terminal observation is retained in the
closure; the original claim and all reservations remain unchanged. Successful
receipt publication takes precedence when a valid receipt is available.
No retry or recovery of an ambiguous claim,
request or write; inspect existing history instead. SQLite is durable for the
same local file, not across disposable runners; it is not the cross-run journal.

## Execution safety

### Reviewed limits and hard ceilings

Values below are ceilings/floors in code, not recommended quotas or default
deployment values. Tighter reviewed values belong to the profile or companion.

| Limit | Current bound | Location |
|---|---|---|
| Attempts per batch | 1–12 | `execution_policy.max_requests` |
| Spacing after previous attempt completion | At least 61 s | `execution_policy.spacing_seconds` |
| Output tokens per validator | 1–32,768 | `validators[].max_output_tokens` |
| Request / response / result | 6,000 / 1,000,000 / 100,000 bytes maximum | `execution_policy.max_*_bytes` |
| Claim wait / poll | 150 / 30 s maximum; poll ≤ wait | `runtime.claim_wait_seconds`, `claim_poll_seconds` |
| Connect / request timeout | 10 / 60 s maximum; connect ≤ request | `runtime.transport.*_timeout_seconds` |
| Curl version check / process exit grace | 5 / 5 s; maximum attempt bound 70 s | `models/infrastructure.py` |
| Checkout / journal Git timeout | 30 / 45 s maximum | `runtime.checkout_git_timeout_seconds`, `journal.git_timeout_seconds` |
| Profile and pinned input documents / infrastructure | 2,000,000 / 100,000 bytes maximum each | `manifests.py` |
| Activation / event | 32,768 / 2,000,000 bytes maximum | `services/authorization.py`, `adapters/github.py` |
| Journal state / receipt bundle | 1,000,000 / 100,000 bytes maximum | `storage/journal.py`, `models/receipts.py` |
| Receipt log framing | 4,000,000 characters, up to 80 chunks, 1,800 base64 characters per chunk | `adapters/github.py` |
| Provider key | 1–512 allowed ASCII characters | `adapters/transport.py` |
| SQLite lock timeout | 5 s | `storage/ledger.py` |
| Learning Commons source stream | 512 MiB maximum; 2 MiB per line, 60 s socket timeout | `adapters/learning_commons.py`, `../sources.py` |

Profile policy also explicitly supplies `provider_id`, `reserved_tokens`,
`minute_tokens`, `daily_tokens`, `reservation_margin`, `max_daily_requests`,
`max_batch_seconds`, `max_approval_seconds` and `paid_budget` (exactly zero).
Token reservations are conservative byte-length + output-cap floors plus the
reviewed margin for prepared requests, not provider tokenizer measurements.
Each attempt fits the allocated minute budget; the aggregate fits the daily
allocation and request-count limit. Owner approval records available daily
tokens/requests within the reviewed policy and an expiry window. Quotas are
reviewed external facts, not dynamically verified by this code.

Preparation requires a batch window at least
`max_requests * 70 + (max_requests - 1) * spacing_seconds` seconds, strictly
shorter than the maximum approval window. The runner checks the actual
remaining window and uses the reviewed runtime attempt bound before each send.
Live receipt checks enforce completion before expiry and the minimum spacing.
Unknown usage is not zero usage, and an overrun receipt is retained.

### Security boundaries

- No live activation in the candidate tree, no fallback, automatic retries or quota bypass.
  Real inference requires separately reviewed rights, infrastructure and approval.
- The owner has the write authority; runner must not inherit named API/GitHub
  credentials. The key is read from stdin only after durable claim checks, passed
  to curl via stdin configuration, never argv or child environment.
- Curl 8.4+ is required for bounded downloads. HTTPS only, TLS 1.2 minimum,
  no redirects, retries, proxies or automatic decompression; private temporary
  request/response files and fixed diagnostics without raw provider error bodies.
- Runner phase diagnostics report fixed start/completion/failure markers for
  admission, claim wait, claim verification, credential read, execution and
  receipt publication. Only explicitly allowlisted validation codes may be
  emitted; arbitrary exception text and tracebacks remain suppressed. Phase
  markers are not receipts, usage evidence or authority to retry a batch.
  Activation/event readers are bounded and reject symlinks.
- Low-level mock reserve/claim/finalize and offline rehearsal adapters are
  local-only. Do not pass real credentials or use their fabricated observations
  as provider evidence. The ordinary store rejects rehearsal results.
- No raw prompt/response publication or automatic canonical acceptance.
  Normalized provisional decisions, evidence IDs, usage, hashes and safe
  diagnostics are not scientific acceptance. Preserve source rights and
  provenance; do not delete, reset or reinitialize the retired journal.

## Testing

From the repository root, with Python 3.12 and Git supporting SHA-256 objects:

```sh
PYTHONPATH=pipeline/src:pipeline/tests python -m unittest test_auditor -v
# One mirrored test module, for example:
PYTHONPATH=pipeline/src python -m unittest auditor.models.tests.test_journal -v
```

Unit test files mirror production modules (`test_<module>.py`), classes use
`Test<ClassName>` or `Test<FunctionName>`, and methods use
`test_<method>_<behavior>` for class methods or descriptive function behavior.
The central architecture, integration and reproducibility suites are explicit
exceptions. The existing [pipeline test loader](../../tests/test_auditor.py)
discovers qualified module names and rejects duplicate IDs, avoiding basename
collisions and unnecessary package markers.

Shared helpers remain flat: `profile_fixture.py` generates synthetic pinned
profiles; `fixtures.py` supplies explicit fixture dependencies, local journal
factories and fake curl; `rehearsal.py` exercises local mock/offline paths;
`readiness_cli.py` is the explicit reconstruction/rehearsal entry point.
Prefer real production services with isolated external dependencies. Integration
tests use real Git CAS and SQLite, including OwnerService/runner with disposable
synthetic profiles, file-only Git, fabricated GitHub observations, source readers,
clock and fake HTTP/key. The marked offline publication adapter remains separate
from live publication. None of these tests provides actual infrastructure or
provider attestation.

The public data inventory checks the release manifest and standard experiment
file layout, not a particular cohort, workflow ID or budget. Candidate validation
uses explicit reviewed pins and reports the resolved experiment metadata. It is
separate from unit tests and from source reconstruction and live execution.

Ordinary [CI](../../../.github/workflows/knowledge-release-v01.yml) verifies a
standalone snapshot without repository history: unit/integration tests, pinned
data/evidence and implementation digests. It does not reconstruct external
datasets unless the separate reconstruction trigger is explicitly selected.

Future network-enabled verification, only after the separate reconstruction
step is approved and a reviewed current-format profile is available:

```sh
PYTHONPATH=pipeline/src python -m auditor.tests.readiness_cli --verify-profile "$profile_path" "$profile_blob"
```

This command reconstructs against the pinned source and exercises isolated
fake-transport rehearsal. It makes no provider requests or production journal
writes and grants no live authority. Do not run it as part of ordinary offline
CI or the structural audit. Full dataset reconstruction is a separate
[pipeline operation](../../README.md#reconstruct-network).

## Evidence and history

- [Data manifest](../../../data/manifest.json) is the source of release data,
  source provenance and pinned implementation/evidence digests.
- [YGG-046 PR #6](https://github.com/getDimaMal/yggdrasil/pull/6) records current
  acceptance gates, structural audit checkpoints and exact-revision CI results.
- [Archived development trials](https://github.com/getDimaMal/yggdrasil/tree/archive/ygg-046-pre-cleanup),
  [pilot history](https://github.com/getDimaMal/yggdrasil/tree/archive/ygg-046-pilot-history)
  and [historical full verification](https://github.com/getDimaMal/yggdrasil/actions/runs/48774109877)
  preserve previous evidence without making it an active dependency.
- [Previous detailed documentation](https://github.com/getDimaMal/yggdrasil/blob/2ae4fba3cdbe6e26b5bb31e810cf1f06621a421ab0dec119ab8ced3ecd06c161/pipeline/src/auditor/README.md)
  is historical, not a current operating instruction.
