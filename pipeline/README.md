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


## YGG-046 — three-validator adapter increment (offline)

`pipeline/src/review_adapters.py` prepares independent requests with a common
WA/VA payload, baseline instructions and six-field response schema; the new
protocol ID is `wa-va-multi-agent-v1`. GPT-OSS-120B (Groq), Nemotron 3.5
Super VL and Muse Ember 1.1 (both OpenRouter :free) are pinned. Validator
IDs are distinct from API provider names; OpenRouter quota is shared.
No model fallback, tools or graph
writes. The provider-specific output limits differ (1200/2048); this is
not a controlled model-quality benchmark. Request bodies stay in memory.
Source descriptions must match the frozen descriptor hashes and preserve
all ancestor groups. Only the first four frozen tasks are supported.
Normalized receipts bind source/task/protocol/payload/request hashes,
provider/model and response hash; usage and schema/evidence IDs are checked.
Comparison explicitly distinguishes missing results, agreement and disagreement;
every completed task remains pending independent review, with three pairwise
comparisons and no automatic majority acceptance. Hashes bind bytes,
not independent truth or a trusted timestamp. A local reservation ledger now protects a reviewed batch; durable cross-runner
storage, rights review and safe live execution of academic data remain open.

Run the new offline fixtures with:
```sh
PYTHONPATH=pipeline/src python -m unittest discover -s pipeline/tests -p 'test_review_adapters.py' -v
```

Connectivity evidence from separate synthetic probes (not WA/VA review results):
- [Groq, 236 tokens, valid JSON and exact model](https://github.com/getDimaMal/yggdrasil/actions/runs/48525245242).
- [OpenRouter, 446 tokens, reported zero cost, valid JSON and exact model](https://github.com/getDimaMal/yggdrasil/actions/runs/48523228940).
- [Muse Ember 1.1, 823 tokens, reported zero cost, valid JSON and exact model](https://github.com/getDimaMal/yggdrasil/actions/runs/48531506478).

These probes used a smaller synthetic schema; the full review schema is
covered by offline fixtures only. No live academic calls are authorized or
performed. The temporary activation workflows are removed; normal CI stays
secret-free. The v0.1 manifest, evidence, frozen implementation and data
are unchanged. All three model identities passed the simple synthetic probe, not a live
full-schema academic review. YGG-046 remains open pending source/provider
rights, durable execution and the four-task comparison.


### ai-auditor — operating checklist (YGG-046 / 03a)

- GitHub Settings → Environments → ai-auditor. Selected branches and
  tags: dev and feature/ai-auditor/* permanently. The latter matches one
  branch-name segment; name branches feature/ai-auditor/ygg-NNN-description.
  No main, general feature wildcard, tags or PR merge refs. Disable
  environment administrator bypass. AI Auditor protection Ruleset
  [29188133](https://github.com/getDimaMal/yggdrasil/rules/29188133)
  is active for refs/heads/feature/ai-auditor/*: restrict creation, updates,
  deletion and non-fast-forward changes. The sole bypass is Repository
  admin (Always), which applies to this Ruleset, not the Environment.
  Review changes by trusted operators: the branch name and bypass role
  do not authorize inference. No additional integration bypass without
  explicit review. If protection is weakened, stop live work until restored.
  Keep the permanent namespace rule; remove obsolete individual exceptions.
  The owner reports the Environment configuration; exact rule verification
  through the connector is unavailable.
- Keep only GROQ_API_KEY for the current Groq-only cohort. On 2026-12-10
  the owner reported deleting OPENROUTER_API_KEY from ai-auditor and revoking
  its provider key. Historical OpenRouter adapters and evidence remain;
  future OpenRouter use requires a separate reviewed authorization and
  credential provisioning. The connector cannot independently inspect
  secret settings or provider revocation.
  Do not duplicate secrets or
  print values; revoke unused credentials when retired. Use only the
  explicitly needed secret in a separate job, read-only token permissions,
  no secrets: inherit and no credentials in command arguments.
- Ordinary CI (push, PR, merge, rerun), local tests and schedules are
  inference-free. Use mocks. Live requests require specific owner approval,
  reviewed exact revision, data rights, model IDs, task IDs, call/token/size
  bounds and expiry. If direct dispatch is unavailable, use a temporary
  single-use activation commit bound to exact branch, actor, previous SHA,
  unique message and first run attempt; remove activation files afterwards.
  Do not loosen environment restrictions to fix a failed run.
- Zero paid budget. Check current account billing, available free limits,
  source rights and provider processing terms before sending data. Explicit
  free model IDs and no fallback. For any separately authorized future
  OpenRouter use, require_parameters, zero price ceilings and shared account
  quota checks apply. Count
  GitHub runner usage too. At most one synthetic request per approved new
  or changed model; reuse successful evidence. No retry on 403/429/5xx or
  timeout; never rotate keys or substitute models to bypass limits.
- Reserve before send; persist safe usage/status/digests, not keys, source
  statements, raw prompts or raw responses. Unknown or interrupted attempts
  stay held. No refund or automatic retry. Independent review is required;
  agreement never changes the graph.
- Before completion: verify CI still uses zero inference, remove temporary
  activation files and obsolete exact branch exceptions; retain dev and the
  protected auditor namespace, and record the ruleset and environment
  administrator-bypass setting in YGG-046.

`review_ledger.py` implements a local SQLite reservation primitive for a
single reviewed batch of up to twelve requests. It pins the plan, expiry,
revision and request identities, aggregates reservations by API provider,
atomically reserves each request once, retains reservations on failures
and blocks pending attempts after a reported token overrun. Use an explicitly
created private file outside the repository; reopen the same file, never
initialize a replacement after loss or failure. An approval reference is
metadata, not proof of authorization. Token reservation floors are local
conservative estimates, not exact provider accounting; actual remaining
account limits must be checked separately. The ledger only persists safe
attempt metadata; no network transport is connected. It is not sufficient
for separate ephemeral Actions runners: a trusted persistent store and
cross-activation deduplication are required before live execution. No live
academic run is authorized by this documentation or the offline tests.


### Cross-run reservation and processing-rights preflight (YGG-046)

The controller-side `review_journal.py` prepares an append-only metadata
snapshot reserving an entire approved batch before any runner is allowed to
send a request. It prevents replay of the same activation, exact request,
or semantic task/model/input identity even if transport parameters change.
A reservation never expires into permission to retry; failed, interrupted,
or never-started jobs leave the reservation held. No raw source descriptions,
request bodies, credentials or model outputs enter this journal.

Durable backing: the protected branch
[`feature/ai-auditor/reservation-journal`](https://github.com/getDimaMal/yggdrasil/tree/feature/ai-auditor/reservation-journal)
has been initialized at pinned genesis `890ae8466448735ea7ddebdeca3a4b5d092323fe4b8b31a8b4efaaae9b1a2548`.
Its tip contains only an empty `reservations.json`, no workflows or source
data. It is covered by Ruleset #29188133. Because the namespace also
matches the Environment allowlist, never add workflows or use this branch
as a runner ref; authorized admins can bypass its rules. Before live work,
verify the remote state and separation of controller and inference runner.

`review_git_store.py` implements the trusted-controller Git adapter:
isolated bare SHA-256 fetch, genesis pin, single-parent append-only history,
expected-head lease, and remote readback. It uses only a separately
authenticated controller; runner tokens remain read-only. It never
initializes missing state or retries an ambiguous push. Local Git integration
tests cover persistence, stale and concurrent writers, deletion, tampering
and duplicate attempts. No live reservation has been published. Public
metadata requires explicit publication approval; the approval flag is
not itself proof of authorization. Historical Groq attempts are not
imported into this new journal and must be handled explicitly before
authorizing a new pilot. The execution gate, verified receipt persistence,
actual controller authentication and production write/readback remain open.

Rights review (2026-12-10): the existing pinned source-rights record
(`data/sources/learning-commons/wa-va-lc-v1.17.0.json`) documents 35 verified
CC BY 4.0 descriptors for the four frozen task pairs, with attribution, and
a historical approval limited to Groq. It is not an authorization for
new routes or new calls. Preserve source/author credits, license and change
notice for permitted derived outputs. No other datasets or personal data.

For OpenRouter, require an explicit reviewed endpoint/provider allowlist,
no training/data collection, zero retention where available, no paid
fallback and current account privacy settings. The academic request builder
now adds `data_collection: "deny"` and `zdr: true` in addition to existing
free-model constraints. These filters alone do not prove the account or
endpoint has the required policy (including safety-retention exceptions).
Check the actual available free routes and model-specific terms before
activation; do not relax privacy constraints merely to make a model work.
Confirm Groq account ZDR and applicable output-use terms, too. No new
academic processing or output publication is approved by this preflight.

References: [OpenRouter terms](https://openrouter.ai/terms),
[privacy policy](https://openrouter.ai/privacy),
[routing](https://openrouter.ai/docs/guides/routing/provider-selection),
[ZDR endpoint list](https://openrouter.ai/api/v1/endpoints/zdr),
[Groq terms](https://console.groq.com/docs/legal/services-agreement),
[Groq data settings](https://console.groq.com/docs/your-data).


### Execution gate (offline mock only)

`review_execution.py` validates exact repository/ref/actor, push event,
first run attempt, approved parent revision, activation SHA, plan digest,
expiry and the last reservation snapshot/commit. An activation message binds
the activation ID, plan digest and reservation commit. Regenerate the
synthetic inputs; reject altered requests. A batch with a missing reservation,
changed head or malformed event is rejected before the callback. The
exclusive local ledger reserves each request before invoking the fixture,
normalizes returned data, persists safe attempt metadata and halts the
entire batch after invalid/unknown responses or accounting overrun.
Not-run requests remain held by the cross-run reservation.

This is a synthetic mock harness, not a live executor: no HTTP client,
API key access, workflow entry point or academic execution is supplied.
The event and journal inputs are currently caller-provided fixtures, not
authenticated GitHub runtime evidence. A fresh local ledger on a different
runner is not sufficient to enforce at-most-once execution. Before enabling
live work, bind actual event data to a controller-authorized one-time push,
verify the real reservation ref and activation commit, prove single-use
launch/claim across runners, validate exact reviewed code and source rights,
apply provider pacing/account limits and persist approved receipts. Do not
activate any workflow or reuse historical calls to test this harness.


### Execution Claim (controller primitive, synthetic fixtures)

The durable journal accepts a second transition: a reservation can receive
one immutable claim bound to its parent reservation commit, plan digest,
activation SHA, run ID and fresh controller nonce. The same protected ref
and expected-head Git lease serialize competing claims. No claim is
returned until readback succeeds. If the push succeeds but its response is
lost, the claim remains consumed; it cannot be recovered to run again.
Claim publication requires explicit metadata publication approval. The
original genesis and reservation format remain valid.

`GitReservationStore.claim` validates the existing synthetic-only gate
before consuming a reservation. No real claim has been written to GitHub.
Integration tests exercise two concurrent controllers on a local bare Git
remote, invalid event, lost acknowledgment and history tampering.
The claim receipt is not a bearer token or a cryptographic authorization.
A trusted controller must authenticate actual GitHub run metadata and
deliver a fresh successful claim directly to exactly one execution
context. A copied receipt, local mock entry point, or arbitrary runner
must not authorize live requests. Controller-to-runner delivery, actual
runner authentication, production writes and live transport remain
disabled/unverified; no cross-runner exactly-once execution is claimed.


### Integrated controller (local mock only)

`review_controller.run_local_mock` combines a fresh Git snapshot, gate,
durable claim, full readback and the local fixture executor in one trusted
process. It does not accept a pre-existing claim receipt as permission.
Concurrent controllers with separate SQLite files compete on the same
Git ref; only the successful claimant reaches the fixture. If claim
acknowledgment is lost or execution fails, the batch stays consumed.
The entrypoint rejects the production remote before performing Git
operations. No actual GitHub runtime authentication, external transport,
remote-runner handoff or durable result publication is implemented by
this harness. The legacy `simulate_batch` remains a local fixture helper,
not an authorization boundary. Do not attach live transport to either
mock path.

The next production increment must verify a specific authenticated runner
and reviewed activation commit, keep the Git-write identity out of the
inference job, and bind a fresh claim to exactly one execution context.
A public claim hash or nonce cannot act as a credential. Do not enable
academic requests until rights, route availability and quota checks pass.


### GitHub Actions read-only runtime preflight

The existing Knowledge Pipeline verification workflow temporarily contained a narrowly gated
read-only preflight for the exact YGG-046 feature branch, owner, first push
attempt and explicit commit message `YGG-046 verify read-only auditor runtime`.
No Environment binding, provider secrets, Git write token, claim or inference
entrypoint is added. It checks real Actions environment/event metadata against
the checked-out commit and single parent, workflow revision, actor and
triggering actor, and confirms the protected journal is readable at its
empty pinned genesis. It only emits bounded metadata, never the event body
or credential values. The workflow retains contents: read permissions.

`review_runtime.py` is a consistency check inside the reviewed workflow,
not cryptographic runtime attestation or authorization to send data.
The Git store only performs read operations in this probe. It deliberately
fails if the journal no longer has its initial empty state; the probe is
not a recovery mechanism. The actual single-use claim/runner handoff and
live transport remain disabled. The one-shot workflow step was removed after successful run
[48542490830](https://github.com/getDimaMal/yggdrasil/actions/runs/48542490830).
The log confirms actual push context, pinned empty journal readback,
75/75 tests, zero inference calls and zero journal writes. The module and
fixtures remain; ordinary CI is restored to its previous workflow bytes.


### Read-only runner handoff (actual Actions probe)

Run [48543159977](https://github.com/getDimaMal/yggdrasil/actions/runs/48543159977)
successfully checked a controller-published synthetic handoff in a real
GitHub-hosted runner. The trusted controller observed the first push run
for the exact activation revision, then published a direct child commit
containing only the synthetic handoff record. The runner verified its own
context, exact run ID, job key, attempt, activation SHA, direct parent and
single-file diff without checking out or executing the child commit.
Both before and after, the protected reservation journal remained at
its empty pinned genesis. No provider secrets or write token were passed
to the probe; zero inference calls and journal writes. Four new tests;
79/79 tests passed. The temporary workflow step and record were removed
from the working branch after the probe; historical commits and run
logs retain the non-secret evidence.

This is a public synthetic consistency probe, not authenticated delivery
of an actual Execution Claim. It never authorizes execution. The next
increment must bind the verified run to a freshly consumed durable claim
and enforce a single execution context, explicit rights and quota
approval, and safe receipt persistence. Do not treat the public record,
run ID or commit as a credential or attach live transport to this probe.


### Durable claim-to-runner synthetic integration

Run [48544073351](https://github.com/getDimaMal/yggdrasil/actions/runs/48544073351)
passed a full synthetic claim-to-runner probe. The trusted operator used
the existing GitHub connector to create and verify two fast-forward
metadata commits in the isolated protected branch
[`feature/ai-auditor/reservation-journal-probe-ygg-046`](https://github.com/getDimaMal/yggdrasil/tree/feature/ai-auditor/reservation-journal-probe-ygg-046):
reservation `87f9a6f5d2df02a306278f4a9b08a06b4011119ac489d83daa87b08eacb7d47b`
and consumed claim `1bac2117f5cd6e2712efa3f101642acf1c820bdaee800341494dcb5893da3c3f`.
The runner regenerated the synthetic plan, checked the actual event,
validated the full journal history, matched the claim to the exact run
and activation revision, and executed one hardcoded offline fixture.
The probe store is read-only and rejects reserve/claim writes. The actual
production journal remained unchanged at genesis. No API credentials,
real inference, canonical changes or runner writes occurred.

This proves real GitHub readback and connector-driven test journal
transitions, not production controller authentication or at-most-once
real inference. The test claim has public metadata and a deterministic
test nonce, not a secret or credential. No new academic authorization.
The temporary trigger and config were removed after the successful run.
The isolated probe journal is retained as non-secret evidence, must
never be used as a workflow ref, and must not be merged into dev/main.
No additional service, token or Environment settings were added.
Next: implement bounded transport and durable receipts, validate rights
and quota/pacing, then review the production authorization path before
any provider call.


### Bounded API transport (not connected to any workflow)

`review_transport.py` implements an isolated curl POST primitive for the
three exact regenerated synthetic payloads. HTTPS only, fixed provider
endpoint, no redirects, proxy, default curl config, automatic retries,
or decompression; 10s connect, 60s transfer, 65s subprocess deadline,
6000-byte request and 1 MB response cap. Require curl >= 8.4.0 for
unknown-length response limits ([curl manual](https://curl.se/docs/manpage.html)).
The key is supplied by a future trusted caller, validated and sent via
stdin configuration; never argv, child environment or error logs. Request
and response files are private and scoped to a temporary directory.
No API key lookup, CLI, workflow integration or production caller exists.
All transport tests use an injected subprocess fixture, never actual curl
network calls. A timeout or uncertain transport outcome stops the session;
HTTP errors/429/5xx do not retry. Normalization and cost validation remain
the responsibility of the existing adapter/executor.

TransportSession enforces approved request identities, expiry, one attempt
per request and per-process rolling 60-second allocated request/token
limits shared across validator IDs on each provider. It rejects over-limit
requests instead of waiting or silently changing the budget. These are
local limits only, not account-wide quota evidence. The current synthetic
probe reservation of 10000 tokens would exceed the previously reported
Groq 8000 TPM limit: a future live plan must use a reviewed compatible
reservation or stop. Never lower token reserves merely to pass the gate.
Existing Git reservation/claim rules still govern cross-run consumption.
Before live use bind actual authenticated production claim/runner,
verify current remaining account quotas and pacing, provider rights,
approved endpoint routes and credential separation, integrate durable
receipts and fail-closed normalization. No academic transport is enabled.


### Result storage (local synthetic Git integration)

`review_results.py` validates an offline normalized result bundle against
the consumed claim, exact prepared synthetic identities, ledger attempt
states, response digests and provider-reported token counts. It records
unknown usage separately from reported tokens, keeps the full reservation
and exposes overruns; no refund, retry, automatic acceptance or canonical
change. A stopped batch records unattempted requests explicitly.
No raw request, raw response, reasoning or credential field is accepted.

`GitReservationStore.finalize_mock` adds one immutable result transition
after claim consumption. The reservation JSON holds only a content hash,
claim commit, timestamp and totals; the normalized mock bundle lives in
a separate content-addressed JSON file in the same Git tree. One atomic
expected-head update publishes both, and readback verifies the entire
history, exact file set, hashes and semantic receipt bindings. Missing
or tampered result files, duplicate finalization and stale heads fail
closed. Existing empty genesis and reservation/claim history remain valid.
The new write method is deliberately limited to local fixture remotes;
both actual GitHub journal refs reject it. No academic or provider output
publication is enabled. The hash is an integrity check, not proof that a
provider produced the result. Production authenticated receipt collection,
durable remote publication, data rights and crash recovery for an
unreported result remain open. If a runner dies before finalization, the
claim stays consumed and usage is unknown; never recreate or rerun it.


### Full local synthetic pipeline and pilot readiness (2026-12-10)

`review_integration.simulate_full_batch` connects the controller, durable
claim, local ledger, bounded curl argument construction, normalization,
atomic result finalization and readback. Its subprocess implementation is
a hardcoded fixture, not a user-supplied network runner. It never reads API
keys or calls curl. Both actual GitHub journals are blocked for this
entrypoint. The fixture tests cover all three validators, HTTP 429,
malformed response, accounting overrun and replay rejection.
Provider transport error codes are preserved where recognized; all other
exceptions are treated as unknown outcomes. No automatic retries.

**Live pilot remains blocked.** Do not extend the mock gate by merely
renaming its mode. Before a separately approved activation, verify:

- Exact Environment branch policy and credential isolation in GitHub;
  trusted controller/runner binding with no replayable live permission.
- Current account-specific limits and zero paid budget. Public Groq free
  table still lists GPT-OSS-120B 30 RPM / 1000 RPD / 8000 TPM / 200000 TPD
  ([rate limits](https://console.groq.com/docs/rate-limits)). Fixture
  reserves are not verified tokenizer upper bounds or live allocations.
- Groq [data controls](https://console.groq.com/docs/your-data) and
  [services terms](https://console.groq.com/docs/legal/services-agreement):
  actual account retention setting and eligibility, permitted output use.
- OpenRouter [terms](https://openrouter.ai/terms) and
  [privacy](https://openrouter.ai/privacy): model-specific terms govern
  output rights and provider handling; select verified free endpoints with
  explicit allowlist, data_collection=deny, zdr=true, no fallback, zero price.
  See [routing](https://learn.openrouter.ai/courses/control-routing/provider-selection).
  Public documentation does not establish actual account settings, eligible
  free routes or remaining quotas. No academic request is authorized.
- Preserve the prior four Groq attempts as historical evidence. Explicitly
  decide whether reuse is scientifically comparable or an independently
  approved new call is necessary; no silent duplicate or overwrite.
- Authenticated remote receipt collection, publication rights and reviewed
  source attribution, exact frozen inputs and output comparison. No
  canonical changes or majority acceptance. Do not retry on missing receipt.

These are blocking checks, not a claim of production readiness.


### Production readiness review: historical request reconstruction (2026-12-10)

[Run 48547274709](https://github.com/getDimaMal/yggdrasil/actions/runs/48547274709)
reconstructed the four frozen tasks directly from the pinned Learning
Commons v1.17.0 node export. All 35 distinct descriptors were checked
against source hashes, metadata, licenses and attribution. All four
regenerated Groq request SHA-256 hashes exactly match the immutable
historical attempts (5,883 actual tokens). All twelve prepared requests
fit the byte cap; the two OpenRouter variants share each task's payload
digest with Groq. No provider call, raw source text publication or
canonical modification. The temporary source-reconstruction step was
removed after success; ordinary CI restored. The metadata-only report
is `evidence/ygg-046-readiness.json`.

Recommend reusing the four historical Groq decisions, with their original
date, lineage, attribution, request hashes and limitations, and comparing
with eight newly authorized OpenRouter requests. Do not fabricate a
historical raw-response hash or relabel historical results as fresh
executions. Original results remain untouched; scientific adjudication
is still required, including the inconsistent relation/rationale in one
historical bar-graph comparison. The computed token reservations are
local byte-count-plus-output floors, not verified provider token bounds.
OpenRouter routing allowlists, when added, will change the request hashes
and require recalculation while retaining identical scientific payloads.

Public provider checks on 2026-12-10: both selected free model IDs are
listed; NVIDIA hosts Nemotron; Google Vertex and Meta are listed for
Muse Ember. The public Nemotron endpoint catalog confirms structured
outputs and zero prompt/completion price. The Muse endpoint API could
not be retrieved in this review. Strict ZDR eligibility and model-specific
output rights for actual routes are unverified. OpenRouter's Safety
Retention update means `zdr: true` alone may permit abuse-related storage
on self-serve accounts; require ZDR only in account privacy settings
(or applicable guardrail) plus a reviewed exact provider allowlist.
Sources: [Nemotron endpoints](https://openrouter.ai/api/v1/models/nvidia/nemotron-3.5-super-vl:free/endpoints),
[Muse model](https://openrouter.ai/meta/muse-ember-1.1:free),
[Safety Retention](https://openrouter.ai/blog/announcements/introducing-safety-retention/),
[routing and ZDR](https://openrouter.ai/blog/insights/run-deepseek-us-eu-servers/),
[model terms](https://openrouter.ai/terms),
[free limits](https://openrouter.ai/collections/free-models).
Eight calls fit the published 50/day and 20/minute ceiling only if
sufficient account allowance remains; no actual quota verification.

Ruleset 29188133 and empty protected production journal were independently
verified. Environment settings API is not accessible to the connector;
owner confirmation or screenshots of branch policies and secret names
(no secret values) still required. Existing Groq ZDR and historical
authorization apply to the old four attempts, not new inference. Next
review actual OpenRouter privacy, account quota, exact eligible routes
and terms, then prepare narrowly scoped authorization and authenticated
result delivery for the eight-request pilot. No live workflow is enabled.


### Strict ZDR account check (2026-12-10)

Owner screenshots confirm All other models / ZDR only, no Safety Retention,
no paid training, no prompt publication, no data discount; owner explicitly
confirmed disabling free-endpoint training. Environment screenshot confirms
ai-auditor, selected branches (dev plus three matching feature branches),
zero tags, admin bypass off, and the two expected secret names. The exact
feature glob is truncated. No key values inspected.

Authenticated metadata-only [run 48549283549](https://github.com/getDimaMal/yggdrasil/actions/runs/48549283549)
used the existing OpenRouter key exclusively for GET /key and /endpoints/zdr.
Free tier confirmed. Neither target model appears in the returned endpoint
list; zero entries meet the exact free/zero-price/explicit structured_outputs
filter. This is a catalog snapshot, not a proof that no free ZDR model
exists under any other configuration or API. No inference or prompt
submission. Public provider registry lists Nvidia retention/training and
Meta 30-day retention; specific endpoint policy may differ. Evidence:
`evidence/ygg-046-zdr-catalog.json`.
First attempted probe in ordinary CI was blocked by the release workflow
secret-boundary test before API access. Restored the original workflow and
ran a separate first-attempt, exact-parent metadata probe; removed the
temporary workflow after success. No relaxation of CI rules or privacy.
Both original OpenRouter model selections are now blocked for academic
execution. Find two alternative free, strict-ZDR endpoints with compatible
structured outputs and reviewed output rights (including other providers
if necessary); do not silently weaken requirements or use paid fallback.
No new academic calls or production journal writes.


### Revised public-source privacy policy (2026-12-10)

The owner clarified that provider retention/training is acceptable for
the verified public academic source subset, and supplied a screenshot
showing free-endpoint training enabled, paid-endpoint training disabled,
prompt publication disabled and workspace data discount disabled.
The current ZDR switch is not visible in that screenshot; the owner's
statement that settings were changed is not independent verification of
ZDR being off. Strict ZDR catalog evidence remains historical and valid.

Keep strict request routing as the default. Explicit
`prepare_review(..., public_training=True)` is an offline-only opt-in
for the two named free OpenRouter validators and the four frozen
Learning Commons v1.17.0 pairs, checking every descriptor for CC BY 4.0
and attribution. Only the routing parameters change; the scientific
payload, schema, exact models, zero price and no fallback stay fixed.
Prior evidence and default request hashes remain intact. Relaxed-route
hashes must be regenerated before any approved pilot. This opt-in does
not authorize sending source data, public disclosure of prompts, new
provider terms, or use of private/personal/restricted sources.
Model-specific input/output terms, source attribution in permitted
processing/sharing, actual account and endpoint availability and
production execution/receipt authorization still require verification.
References: https://creativecommons.org/licenses/by/4.0/legalcode.en,
https://openrouter.ai/terms, https://openrouter.ai/blog/insights/model-routing/.
No live transport or workflow is enabled by this change.


### Full six-field synthetic probe after public-data privacy revision

Owner's subsequent screenshot confirms All other models ZDR is off;
previous screenshot confirms free-endpoint training enabled and prompt
publication disabled. The authorized [run 48552163483](https://github.com/getDimaMal/yggdrasil/actions/runs/48552163483)
used the pinned reviewed parent and the existing OpenRouter key for
one independent synthetic POST per named model. Jobs were serialized,
first attempt only, exact free IDs, require_parameters, max_price zero,
no fallback or retry. Offline verification passed (103 tests).
Both attempts returned the transport classification `http_error`;
neither produced a validated six-field result. The old transport did
not preserve the numeric HTTP status, so the precise reason, provider
route, token usage and reported cost are unconfirmed. No academic data
was submitted, no production journal changes, no automatic retry.
The temporary workflow is removed; evidence is
`evidence/ygg-046-full-schema-probe.json`.
A bounded transport diagnostic now preserves only the numeric HTTP
status in a ValidationError subclass without including error bodies.
Review endpoint schema support and actual route eligibility before
separately authorizing any new attempt. Do not retry these two probes.


### Route diagnostics after full-schema failures (2026-12-10)

Read-only [run 48553104837](https://github.com/getDimaMal/yggdrasil/actions/runs/48553104837)
confirmed authenticated GET /key succeeds with both curl and urllib,
free tier true. GET /models/{author}/{slug}/endpoints for each selected
free ID returned HTTP 200, but the filtered endpoint lists were empty.
The probe did not separately record the raw endpoint count or unexpected
shape/name-field counts; this is not conclusive evidence of no routes.
No new inference. Original successful two-field probes used urllib and
a single user message, whereas the failed full-schema probe used curl,
system+user messages and six fields. Exact model IDs, max_tokens=2048,
strict JSON Schema, require_parameters, zero max_price and no fallback
were unchanged. GET success does not prove POST compatibility.
Official documentation states structured-output support is endpoint-specific:
https://openrouter.ai/docs/api/api-reference/endpoints/list-all-endpoints-for-a-model
and https://github.com/OpenRouterTeam/docs/blob/main/guides/features/structured-outputs.mdx.
Next check authenticated user-filtered model catalog and distinguish
raw endpoint count from normalization failure, then if eligible,
authorize a single controlled synthetic diagnostic changing one variable
at a time, retaining numeric HTTP status and allowlisted error type only.
No automatic retries, schema weakening, paid fallback, or academic calls.
Temporary workflow removed; evidence: evidence/ygg-046-route-diagnostics.json.


### Account catalog conclusion and next validator selection (2026-12-10)

[Run 48554504483](https://github.com/getDimaMal/yggdrasil/actions/runs/48554504483)
successfully read the authenticated /models/user catalog: 340 model
records, neither original free model ID present, zero candidates under
the exact :free/zero-price/explicit structured_outputs filter. Both
exact model endpoint requests returned HTTP 200 with a raw empty array.
The conditional urllib POST was skipped; zero inference and academic
calls. This resolves the earlier endpoint-count ambiguity, not the
precise cause of the historical POST errors. Catalog availability can
change. Evidence: evidence/ygg-046-account-catalog.json. Temporary
workflow removed; ordinary CI unchanged.

Stop diagnosing the original pair for this pilot. Keep the four
verified historical Groq results and target two additional distinct
model families, subject to owner agreement and actual free-tier access.
Potential alternatives: Qwen 3.8 27B via existing Groq account
(https://console.groq.com/docs/rate-limits) and a different model family
via Cloudflare Workers AI (https://developers.cloudflare.com/workers-ai/features/json-mode/
and https://developers.cloudflare.com/workers-ai/platform/pricing/).
These are candidates only. Groq strict constrained decoding is documented
for GPT-OSS 20B/120B, not Qwen; Cloudflare JSON mode does not guarantee
schema adherence. Consider provider-specific JSON generation with exact
local six-field validation, rejecting invalid output and retaining the
same scientific input and no retry; this is a proposed change, not
implemented or approved. Verify specific model availability, licensing,
free quota and account access before activation. No new credentials,
paid fallback, academic transmission or production journal writes.
Do not grow execution infrastructure beyond what this pilot requires.


### Groq-only pilot cohort (2026-12-10)

Owner confirmed all three model IDs allowed at organization level. Select
GPT-OSS-120B (retain four historical results), Qwen 3.8 27B and GPT-OSS-20B.
Two model families, one provider; correlated errors remain possible.
Keep historical OpenRouter cohort and evidence. No Cloudflare required.
GROQ_PILOT is explicit; unchanged baseline schema, low reasoning effort,
1200 completion tokens, same key. Comparison rejects mixed cohorts.
Actual project permissions, free tier and available quota remain pending.
Docs: https://console.groq.com/docs/structured-outputs and
https://console.groq.com/docs/reasoning. No live execution enabled.
Next: one full-schema synthetic request per new model, then separately
approved academic pilot. No retries or repeated GPT-OSS-120B calls.


### Groq access preflight (2026-12-10)

All ordinary CI checks on the Groq cohort passed (107 unit tests).
Read-only [run 48559846070](https://github.com/getDimaMal/yggdrasil/actions/runs/48559846070)
returned HTTP 403 from authenticated GET /openai/v1/models with existing
GROQ_API_KEY. No prompt or inference, no model availability or remaining
quota confirmed, no production journal changes. The numeric status alone
does not establish why catalog access was forbidden or whether chat
completions are permitted. The free-tier rate limits in public docs are
not evidence of the actual account billing plan. Owner's organization
allowlist screenshot remains valid; billing tier not yet independently
confirmed. Obtain confirmation of Free tier and current project limits
before separately bounded synthetic requests; no automatic retry or paid
fallback. Temporary GET-only workflow removed. Evidence:
`evidence/ygg-046-groq-access.json`.


### Groq synthetic preflight outcome (2026-12-10)

Owner screenshots confirm Free $0 Current Plan, Default Project allowed
models and no custom project limits (organization defaults inherited).
Public docs list 30 RPM/1000 RPD/8000 TPM/200000 TPD for each model.
Authorized [run 48561092510](https://github.com/getDimaMal/yggdrasil/actions/runs/48561092510)
passed offline verification. Combined local reservation floor including
256 framing allowance per request was 7452 tokens (not an authoritative
provider token bound). First exact full six-field Qwen synthetic POST
returned HTTP 403, matching earlier catalog denial. Stop on first error;
GPT-OSS-20B was not called. No validated response or quota headers, no
actual usage confirmed, no retry or academic calls. No production journal
writes. Reason for denial not established: inspect provider account/key
permissions or support; do not bypass access restrictions. Temporary
workflow removed; evidence: evidence/ygg-046-groq-synthetic-probe.json.


### Owner-authorized fresh Groq permission diagnostic (2026-12-10)

[Run 48562296759](https://github.com/getDimaMal/yggdrasil/actions/runs/48562296759)
passed offline verification; one fresh exact Qwen synthetic POST again
returned HTTP 403. Bounded error parsing did not obtain an allowlisted
error code; no raw body or credential logged. GPT-OSS-20B not run after
first error. Actual usage unknown; no automatic retry, academic prompts
or production journal writes. Temporary workflow removed. Evidence:
`evidence/ygg-046-groq-permission-diagnostic.json`.
Check project-level model permissions and Model Terms in the provider
console; if no block is visible, use Groq support to resolve the refusal.
Do not repeatedly issue the same request or bypass access restrictions.


### Successful Groq curl diagnostic (2026-12-10)

[Run 48563168496](https://github.com/getDimaMal/yggdrasil/actions/runs/48563168496)
passed offline verification and both bounded full-schema synthetic POSTs
using existing review_transport._curl_once with numeric quota-header
capture. Qwen HTTP 200, 669 tokens; GPT-OSS-20B HTTP 200, 616 tokens.
Both normalized six-field decisions are equivalent and schema-valid;
combined 1285 actual tokens, local reservation 7452. Both report 1000
request and 8000 token limits. Remaining quota at observation sufficient
for the second request, not a future quota guarantee. Qwen request hash
unchanged from urllib refusal. Yesterday's curl run 48349358059 also
succeeded, but used the earlier environment and model. Current transport
comparison supports use of curl; exact cause of urllib 403 not established.
No settings/permission changes, automatic retries, academic calls or
production journal writes. Temporary workflow removed; evidence:
`evidence/ygg-046-groq-curl-diagnostic.json`.
Next: verify rights and frozen eight-request plan with actual Groq-only
cohort, authorize production execution and durable receipts; retain four
historical GPT-OSS-120B results. No live academic executor enabled here.


### Frozen Groq academic cohort preparation (2026-12-10)

Run 48563951299 verified 107 offline tests, reconstructed all 35 pinned
source descriptors and matched four historical GPT-OSS-120B request
hashes. Eight new requests (four per Qwen and GPT-OSS-20B) share each
task's scientific payload digest with GPT-OSS-120B. Request hashes,
byte lengths and local reservations are frozen in
`evidence/ygg-046-groq-academic-preparation.json`. Regenerate with
`PYTHONPATH=pipeline/src python -m review_readiness --groq-pilot`.
The local reservation is 43,362 tokens (4,905–5,711 per request),
including 256 framing allowance per request. This is an estimate,
not measured use or guaranteed provider tokenizer bound. Conservative
shared allocation: eight requests, 8,000 tokens/minute, 200,000/day;
serialize and space requests so no two reservations occupy one rolling
minute. Actual remaining provider quota must be checked at execution.
No provider calls, credentials, canonical changes or production journal
writes. The temporary preparation step was removed. The report is not
an authorization manifest or a claim. The transport, execution gate and
result finalizer still intentionally reject live academic scope. The
next change must bind the frozen requests to an authenticated durable
reservation/claim and validated result receipt without bypassing these
gates. Confirm model terms and source attribution before activation.


### Frozen academic candidate and local reservation rehearsal (2026-12-10)

Run 48565803105 verified 111 tests and the complete reconstructed candidate
against the eight pinned request hashes, 35 descriptors and four historical
requests. Run 48566148232 verified 113 tests plus durable reservation of
all eight exact requests (43,362 estimated tokens) in an isolated temporary
SHA-256 bare Git repository. A fresh controller re-read and validated the
journal; a second activation was rejected without changing the state.
Reproduce with `PYTHONPATH=pipeline/src python -m review_readiness --verify-frozen-reservation`.
Evidence: `evidence/ygg-046-academic-reservation-rehearsal.json`.
The local-only wrapper rejects real remote stores. The temporary CI steps
were removed and the original ordinary workflow restored byte-for-byte.
No claim, live provider calls, production journal writes, canonical changes
or execution authorization. Next: authenticate the production reservation
and runner claim path, bind validated result publication, and confirm
current quota, account settings, source attribution and applicable rights.


### Academic activation and claim binding (2026-12-10)

Run 48567341424 passed 114 tests and a local Git claim rehearsal for
all eight exact academic request identities. `review_academic_gate.py`
requires canonical activation metadata, only one added activation file,
exact reviewed parent revision, pinned dedicated workflow/job identity,
first-attempt owner push, and reservation/claim binding. Five invalid
activation variants and a replay were rejected. Reproduce offline with
`PYTHONPATH=pipeline/src python -m review_readiness --verify-frozen-claim`.
Evidence: `evidence/ygg-046-academic-claim-rehearsal.json`.
Runner metadata in this rehearsal is fabricated, not independent GitHub
attestation. The dedicated production workflow is not installed or enabled.
No production claim, provider calls, credentials, or canonical changes.
The next step is a real read-only runner/controller handoff with independently
observed GitHub run metadata, followed by bounded transport and validated
receipt publication. Ordinary verification workflow restored byte-for-byte.


### Actual read-only academic runner handoff (2026-12-10)

Dedicated workflow run 48568347488/job 149229230793 independently matched
its owner push context, exact activation parent/tree delta and controller
observation of the real GitHub run/job. The controller published only
public metadata in the immediate child of the protected branch tip; the
runner read it without checkout or execution. The eight-request frozen
evidence digest was verified. The production journal was read before and
after and remained at genesis. Ordinary CI run 48568347218 passed 117 tests.
Evidence: `evidence/ygg-046-academic-runner-handoff.json`.
No secrets, inference, production journal writes or execution grant.
The workflow and temporary activation/observation files were removed.
This verifies read-only runtime/controller consistency, not cryptographic
attestation or a consumed production claim. The controller connector does
not expose all actor/attempt fields; actual runner context checks them.
Next: bounded academic transport and normalized receipt validation, then
explicitly authorized production reservation/claim and execution.


### Frozen academic transport and receipt rehearsal (2026-12-10)

Run 48571092614/job 149239009550 passed 117 tests and six exact eight-request
academic transport scenarios with hardcoded fake curl and virtual pacing.
The successful scenario processed eight fixtures with seven 61-second
intervals after completion; failure scenarios (429, unknown outcome,
invalid response, token overrun and insufficient wait) each stopped after
one fixture. The entire 43,362-token local reservation remains held.
Normalized receipts were validated and stored/read back in exclusive
content-addressed local files; five receipt mutations were rejected.
Reproduce via `PYTHONPATH=pipeline/src python -m review_readiness --verify-frozen-transport`.
Evidence: `evidence/ygg-046-academic-transport-rehearsal.json`.
No real provider calls or production journal writes. All fixture decisions,
usage and virtual timings are non-scientific test data. The existing
synthetic entrypoints still reject academic scope. Production integration
requires trusted live claim, approved account/rights/quota, actual transport
and durable authenticated result publication. The temporary CI step was removed.


### Atomic academic result publication rehearsal (2026-12-10)

Run 48572055888/job 149242443584 passed 119 tests and a complete local
reservation → claim → paced mock execution → atomic Git result publication.
The pointer and content-addressed eight-result bundle share one Git commit.
A fresh isolated reader verified the entire append-only history using pinned
request metadata and evidence IDs, without reconstructing source descriptions.
Tampered results and repeated publication were rejected; the ordinary store
rejected the offline academic bundle rather than admitting fixture conclusions.
Reproduce with `PYTHONPATH=pipeline/src python -m review_readiness --verify-frozen-publication`.
Evidence: `evidence/ygg-046-academic-publication-rehearsal.json`.
No real API calls, production writes, or canonical changes. Production live
receipt admission remains disabled; a trusted run-specific claim, actual
transport, authenticated receipt delivery, current rights and quota approval
are still required. Temporary CI step removed.


### Dormant production pilot integration (2026-12-10)

Run 48574100872/job 149249795164 passed 124 tests, including explicit
approval/budget validation, live receipt schema and real-time pacing checks,
missing/reordered/duplicate chunk rejection, fixture rejection and the
dedicated workflow boundary. See evidence/ygg-046-production-integration.json.
No activation file exists and the production journal remains empty.

Owner-side sequence (not yet authorized):
1. Verify the protected namespace and exact Environment rules, current Groq
   Free settings and conservative remaining shared limits across project/models,
   and CC BY attribution/data handling. No simultaneous other API traffic.
2. Explicitly approve the reviewed commit, eight exact requests, 43,362 local
   reserved tokens, zero paid budget, and publication of only normalized
   public-source receipts. Record the account, rights and Environment checks
   in the owner approval record; expiry at most one hour.
3. Construct the canonical plan and reservation via review_academic_approval
   and review_academic_controller; an authenticated external owner Git client
   must atomically publish and verify readback against the expected journal head.
   The protected owner publishes only pipeline/.academic-activation.json as a
   single child of the reviewed revision, with the exact activation_message.
4. Independently observe the exact GitHub push run and academic_pilot job.
   Publish the one-use claim as an immediate child of the reserved journal
   head, with CAS and readback. The runner validates actual GitHub context,
   exact plan and source reconstruction, approval and the claimed journal
   transition. No GitHub write credential enters the job. The Groq key is
   passed through stdin and read only after the gate. The runner sends once,
   with real 61-second completion spacing and the previously reviewed bounds.
5. Independently retrieve the exact successful job logs. The bounded base64
   chunks contain only normalized receipts; decode and validate provenance,
   exact attempt coverage, timing, usage and digest. Atomically publish the
   result pointer and live bundle to the journal through the trusted owner
   controller; verify a fresh readback. The log delivery is not a signature
   from Groq: trust rests on the reviewed runner and independent GitHub read.
6. No automatic rerun, retry, fallback, recovery of unknown outcomes or
   canonical changes. Compare with the four historical results and adjudicate.

The workflow is dormant without the exact owner activation. Its actual
production execution and external authenticated controller publication remain
unverified. The source, account and Environment approvals must be current;
metadata assertion alone is not proof of provider quotas or legal rights.


### Production pilot and source-based scientific review (2026-12-10)

Authorized run 48576252805 completed eight new requests (13,172 tokens
reported by Groq against a 43,362-token reservation, no overrun or retry).
The protected journal contains all eight normalized receipts in result commit
`798190c180532c722000e3ddfa244551ee55569a4be832625193aa3c08c7d958`,
bundle SHA-256 `29c5ae81d3e1a907ab4ad7453b98344991ece68a9b0b326f6d2666f8ac3a937a`.
The consumed activation file was removed. Actual billing was not independently
verified. The comparison retains the four historical conclusions and all eight
new receipts by identity; four relation disagreements and three grade
disagreements, no missing result. See
`evidence/ygg-046-academic-pilot-comparison.json`.

Read-only run 48580322191/job 149271950652 passed all 124 tests,
verified the complete journal history and read the published live bundle using
its production validator, and reconstructed 35 pinned CC BY descriptors.
The eight primary descriptions and VA height-comparison parent were checked
against their pinned hashes. Only two licensed public primary descriptions
were printed with attribution to resolve exact wording; no full prompts,
provider response envelopes, credentials, inference or journal writes.
The temporary CI step was removed.

`evidence/ygg-046-academic-scientific-review.json` records a separate
AI-assisted, post-hoc source review of all four pairs, including counterexamples,
grade metadata rule, uncertainty and provenance. Proposed relations in frozen
order: related_not_overlapping, related_not_overlapping, partial_overlap,
partial_overlap. None is automatically accepted into the canonical graph.
The last pair has no model label matching the provisional review. Majority
labels disagree with the provisional review in two of four cases. These are
small-sample descriptive observations, not model accuracy or human-certified
gold labels. Four Qwen rationales have 496 characters and abrupt endings;
format conformance alone is insufficient for scientific quality. No additional
model calls or canonical changes.


### Final review corrections (2026-12-10)

The completed pilot's exact pre-fix history is retained at
`archive/ygg-046-pilot-history` (head
`1d92cd64172ed9fbcd6d476434023479e32c1cffe1cfb13d9c0012784d7777e2`),
including the reviewed revision
`480c2398fa34c4086ac12ebe74cb995720757e67c2b11041d1650edfc31b0544`
and consumed activation
`b0298aa8ede1b834fe469cb44ea92b8fd3ca7956c7eab374f35770962ede5202`.
The archive is a retention ref, not an execution branch; it must not be deleted
until an independently verified archive tag or equivalent retention ref exists.
The activation file remains absent from the current tree. The protected journal
and its result bundle are unchanged. Git history and hashes establish consistency,
not provider attestation. The connector does not expose tag creation or tag
protection, so this interim archive branch is retained for YGG-060.

The public PR description no longer contains the internal tracker URL. This
is not a purge of prior public edit history or a claim that the URL was never
visible. Live receipt validation now rejects an attempted request finishing at
or after approval expiry, including unknown outcomes. Earlier completion is
accepted; an invalid bundle cannot release the durable reservation. The original
production receipts all finish before expiry. Updated transport and result
module docstrings describe the actual gated production path, not just fixtures.
No inference or journal mutation is required for these corrections.
