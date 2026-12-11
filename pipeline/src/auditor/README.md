# Auditor

The auditor is a functional domain of the Knowledge Pipeline. It prepares
bounded scientific reviews, validates execution and publication, and verifies
recorded research evidence. The current implementation supports the reviewed
academic alignment experiment; it is not yet a general execution engine.

## Architecture

Domain-oriented modular monolith with application controllers, models,
services, storages, adapters, protocols and configuration. No separate view
is required for machine-readable receipts. Use only layers that have a
justified responsibility.

| Subsystem | Responsibility |
|---|---|
| `models/` | Contracts, integrity, catalog and context models, reservation transitions, wire and receipt validation |
| `config/` | Explicit, bounded, hash-checked configuration and historical codecs |
| `protocols/` | Pure scientific methods, independent of I/O, providers and execution policy |
| `adapters/` | Provider transport, reviewed destinations, GitHub metadata/receipt framing, source access |
| `storages/` | Git CAS/history/readback and SQLite accounting; injected scientific checks |
| `services/` | Preparation, planning, authorization, execution, publication and research verification |
| `controllers/` | Public operations and explicit composition of reviewed dependencies |
| `tests/` | Cross-component tests and shared offline fixtures |

Dependency direction: models depend only on models; config on models/config;
protocols on models/protocols; storages on models/storages; adapters on
models/config/adapters; services on models/config/adapters/storages/services;
controllers compose the underlying subsystems. No cycles or import-time
application I/O. Tests are colocated with their subsystem; shared fixtures
remain under `tests/support/`. Use implicit namespace packages; add
`__init__.py` only for justified functional or packaging needs.

## Configuration and composition

- [providers.json](config/providers.json): approved credential destinations
  and secret names, independently pinned by the loader. No secret values.
- [models.json](config/models.json): model IDs and provider references.
- [experiments.json](config/experiments.json): registered experiment IDs,
  method IDs and pinned profile references; registry itself independently pinned.
- [storage.json](config/storage.json): current remote, journal ref, genesis
  and storage policy; independently reviewed pin.

`controllers/composition.py::compose_experiment(id)` selects an explicit
registered profile and supported method. The method is pure; the profile
supplies source, task selection, model cohort and execution policy.
`services/experiment.py::Experiment` combines them. Current historical
profiles contain pinned evidence of completed research. A future prospective
profile must be prepared and reviewed before new responses exist.

The public verification boundary is `auditor.verify_research()`, currently
selecting the historical profile; [validate_research.py](../validate_research.py)
is its thin Pipeline CLI entry point. Owner operations are exposed through
`controllers/owner.py::OwnerController`. The retired runner entry point
`controllers/runner.py::main` fails closed without an independently reviewed
`ExecutionContext`. Registry membership is not permission to execute.

The temporary source adapter delegates to the existing Learning Commons
reader; it uses the profile's pinned source rather than today's defaults.
Generic source registry/adapters, review engine, storage layout, CLI and
testing changes are tracked in the project backlog.

## Contracts and historical compatibility

New approval and result envelopes use neutral schema names with an explicit
integer version:

- `owner-approval`, version 1: the only accepted current approval format.
- `execution-results`, version 1: shared envelope with mandatory mode
  (`offline_mock`, `academic_offline_rehearsal`, or `academic_live`).
  Each mode has distinct validation and publication rules.
- Current GitHub log framing: `AUDITOR-LIVE-RECEIPT`, bounded chunks,
  canonical encoding and digest checks in `adapters/github.py`.

Historical approval, result, validator snapshot, plan and journal formats
remain readable through their explicit compatibility paths. Verify original
bytes/hashes before interpreting historical records; never rewrite them.
Legacy approval, result envelopes and log markers cannot authorize new
execution or publication. Historical identity and provider snapshots are
provenance, not current transport authority. The v1 journal codec retains
its existing bound of 12 attempts.

## Execution safety

Ordinary CI and offline rehearsals use no model calls or production secrets.
The consumed historical activation and one-shot workflow are retired; never
reuse them. A new execution requires a fresh reviewed plan and trusted
external context, not merely a matching metadata file.

- Verify rights, provider terms, model availability, account settings and
  free quotas for the exact request set and reviewed revision. Zero approved
  paid budget; no paid fallback, quota bypass, key/model rotation or automatic
  retries. Local caps are not evidence of actual provider quotas.
- Use reviewed credential destinations and protected infrastructure.
  Historical deployment settings are owner-reported, not independently
  confirmed. See the [archived deployment requirements](https://github.com/getDimaMal/yggdrasil/blob/1b254ed874c9319d294a21c4ca292d993a0e3c93b8b264dbade876cd51adeb67/pipeline/README.md#execution-boundary);
  verify actual protections before any new run, stop if weakened.
- Keep secrets out of code, logs, arguments and inherited runner environment.
  Use read-only runner GitHub permissions; read the provider key through stdin
  only after source, plan, destination, quota, runtime and claim checks.
- Persist reservation first; bind the actual first owner push workflow/job
  to a single-use claim with CAS and readback. Only one batch may be open.
  A previous batch must be finalized or explicitly closed before another
  reservation. Closure is terminal; retain attempts and reserved tokens,
  never reclaim/finalize or refund closed batches. Claimed abandoned batches
  may be closed only after the execution window expires.
- Enforce reviewed request/token/size/time bounds and completion spacing;
  stop on overruns and unknown outcomes. No completion at or after expiry.
- Bind finalization to the exact observed successful workflow and job.
  Fetch normalized receipts via the trusted owner reader; verify provenance,
  coverage, timing, usage, digest and canonical encoding. Publish pointer and
  bundle atomically with CAS/readback. Metadata consistency is not attestation.
- No raw prompts, responses or credentials in publication. No automatic
  scientific acceptance or canonical graph changes.

Keep the production journal named in storage.json and its entire history;
do not merge it into dev, delete it or reinitialize it. Preserve the verified
archive ref `archive/ygg-046-pilot-history` until a protected replacement is
verified. Namespace migration is separate backlog work. A future launch must
verify infrastructure and obtain explicit owner authorization.

## Testing

From the repository root:

```sh
PYTHONPATH=pipeline/src:pipeline/tests python -m unittest test_auditor -v
PYTHONPATH=pipeline/src python -m unittest auditor.models.tests.test_journal -v
PYTHONPATH=pipeline/src python -m unittest auditor.adapters.tests.test_github -v
```

The current Pipeline discovery bridge imports central and colocated modules
by qualified name, rejecting missing/empty/duplicate tests. Generic provider
and transport tests use synthetic pinned `.example` fixtures; historical
tests use frozen cohorts and isolated fake transport. No test fixture grants
real execution or changes production destinations.

For network-enabled historical reconstruction and local publication rehearsal
(no inference), run from the repository root:

```sh
PYTHONPATH=pipeline/src python -m auditor.tests.support.readiness_cli --verify-frozen-publication
```

The [full verification workflow](../../../.github/workflows/knowledge-release-v01.yml)
additionally reads the actual historical journal. Ordinary standalone
verification checks stored evidence, not fresh source text or remote receipts.

## Research evidence

The [historical profile](../../../data/reviews/manifests/wa-va-math-multi-agent-v1-profile.json)
binds the [preparation manifest](../../../data/reviews/manifests/wa-va-math-multi-agent-v1.json),
[validator snapshot](../../../data/reviews/manifests/wa-va-math-multi-agent-v1-config.json),
[infrastructure snapshot](../../../data/reviews/manifests/wa-va-math-multi-agent-v1-infrastructure.json),
[comparison](../../../data/reviews/results/wa-va-math-multi-agent-v1.json) and
[assessment](../../../data/reviews/assessments/wa-va-math-multi-agent-v1.json).
The configuration snapshots were reconstructed during refactoring, not
captured at launch. Findings are provisional, not a human-certified benchmark.
The [data manifest](../../../data/manifest.json) records original provenance.

- [Archived pilot evidence and workflow](https://github.com/getDimaMal/yggdrasil/tree/1d92cd64172ed9fbcd6d476434023479e32c1cffe1cfb13d9c0012784d7777e2)
- [Historical pilot run](https://github.com/getDimaMal/yggdrasil/actions/runs/48576252805)
- [Original result bundle](https://github.com/getDimaMal/yggdrasil/blob/798190c180532c722000e3ddfa244551ee55569a4be832625193aa3c08c7d958/result-29c5ae81d3e1a907ab4ad7453b98344991ece68a9b0b326f6d2666f8ac3a937a.json)
- [Post-refactor full read-only verification](https://github.com/getDimaMal/yggdrasil/actions/runs/48774109877)
- [Complete pre-consolidation documentation](https://github.com/getDimaMal/yggdrasil/blob/1b254ed874c9319d294a21c4ca292d993a0e3c93b8b264dbade876cd51adeb67/pipeline/README.md)

These links preserve historical evidence and engineering decisions, not new
execution instructions. Keep current operating instructions in this README;
record new research in versioned evidence, not an appended development diary.
