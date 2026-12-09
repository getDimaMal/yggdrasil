# Synthetic queue v1

This is a mock-only integration test of the dispatcher, not an autonomous production service.
No API key or real academic source is accepted by this module.

## Manifest and state

The ordered manifest contains three original synthetic pairs, with versioned task IDs and
a SHA-256 digest of the canonical manifest. Each reservation binds that digest, task ID,
protocol, provider, model and exact request digest. Changing any fixture invalidates existing
state for this version; use an explicitly reviewed new version rather than overwriting state.

State lives in the dedicated public branch `state/auditor-queue-mock-v1`. SQLite and JSON
must agree on restoration. Every mutation is committed via the existing non-force push
barrier. No source statements, credentials or production data are stored here.

## Dispatch and pauses

- At most two tasks per execution, in manifest order.
- A new runner restores the existing state before choosing the next pending task.
- A previously attempted task is never automatically submitted again.
- An unresolved lease, unknown outcome, terminal failure or provider 429 pauses the entire queue.
- Remaining provider quota headers are checked before choosing the next task; an insufficient
  remaining quota pauses the queue across restarts. Missing headers do not certify quota availability.
- Local reservation limits: 10 calls / 50,000 reserved tokens per UTC day and
  4 calls / 20,000 reserved tokens per rolling minute. These are mock test settings,
  NOT the live Groq configuration. Request bytes plus output cap is a heuristic.
- A successful batch boundary permits continuation on the next runner.
  A failure/quota pause does not currently have an authorized clear or reconciliation operation;
  stale quota headers can hold the queue indefinitely. No automatic retry or quota reset.
- Read-only verification never dispatches a task.

The workflow runs offline regressions on ordinary changes. A single explicitly activated
push verifies two batches on independent runners and a final read-only restore. No
schedule, live Groq queue or real-source processing is enabled.

## Remaining gates

Implement a versioned control log for explicit pause/resume and reconciliation without
erasing attempts, distinguish time-limited quota pauses from ambiguous provider outcomes,
enforce live per-project limits and account for other callers, protect state refs, and test
the bounded multi-task live path on original synthetic examples before processing standards.
Real-source processing remains gated by the exact source licensing and provider terms.
