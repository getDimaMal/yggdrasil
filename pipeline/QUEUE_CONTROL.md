# Queue controls v1 (synthetic mock pilot)

The control journal is stored alongside attempts in SQLite and JSON in
`state/auditor-queue-control-mock-v1`. All writes use the non-force Git
checkpoint barrier. Each control event binds the manifest hash, previous
event digest, sequence, timestamp, actor label, action and exact target.
Replay validates transitions and the digest chain. This detects accidental
inconsistency, not malicious history rewriting; branch protection is pending.

| Command | Effect |
|---|---|
| status | Read-only state inspection; no provider calls |
| pause | Block dispatch at the next selection boundary |
| resume | Clear the operator pause, not an unresolved attempt or quota observation |
| ack_quota | Acknowledge the exact currently blocking completed mock quota observation |
| abandon | Explicitly exclude an already finished unknown/failed/429 attempt; preserve it permanently |
| dispatch | Process up to two pending synthetic tasks |

Abandon is not a retry, deletion, acceptance or proof that a provider did
not execute a request. A completed run with abandoned attempts is reported
as completed_with_abandoned, distinct from full completion. The journal
retains the original attempt and reserved usage. An orphan leased attempt
cannot be abandoned with this pilot command: it may still have an active
worker; an explicit proven-stopped reconciliation protocol is pending.
Resume never overrides unresolved leases. Quota acknowledgement is only a
mock control, not a real quota reset or permission to evade limits. Local
reservation limits still apply. Stale quota data must be refreshed from an
authorized provider observation before live use.

The actor label is recorded but not a cryptographic identity or authorization
proof. The workflow has repository-scoped write permission in the mutation
jobs; it is explicitly activated and uses only mock fixtures. The prototype
does not promise instant cancellation of a request already durably leased.
No actual Groq key or real-source data is used. No schedule is enabled.

Next: enforce real operator authorization, protect state refs, distinguish
orphaned leases from active jobs, add verified quota reset observations,
test bounded live synthetic batches, then source rights review before any
actual academic data is sent.
