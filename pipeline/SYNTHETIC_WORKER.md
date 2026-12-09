# Synthetic worker pilot

This is a deliberately bounded integration test, not a real-source queue.
It uses one fixed, locally authored rectangle problem pair, with expected
relation wa_broader. No source download or real academic data is involved.

## Execution protocol

1. Prepare request and calculate its digest and conservative token reservation.
2. Restore the dedicated Git state branch and verify its SQLite/JSON agreement
   and exact synthetic task identity.
3. If any attempt already exists, return its persisted state without calling
   the provider. A held lease or ambiguous outcome is never retried automatically.
4. Reserve quota and persist the lease via a non-force Git push; confirm the
   remote head. Any failed or ambiguous push stops before inference.
5. Call the selected provider once. Validate the structured decision, required
   evidence IDs and token accounting; do not accept it as canonical knowledge.
6. Re-fetch state, verify the same lease, finish the transaction and push the
   provisional result or safe failure code.
7. Restore from an independent read-only runner without an API key.

Separate branches: state/auditor-worker-mock and state/auditor-worker-groq.
The existing state/auditor-synthetic branch remains dedicated to mock checkpoint
tests. These public pilot branches may contain original synthetic decisions
and usage only. No credentials, dataset text or real-source decision publication.

Ordinary pushes run offline regression tests and mock verification. Only a
specifically activated push to the feature branch, first attempt, can invoke
the one-call live pilot. Free Groq only, no paid fallback. Model does not have
tools or repository write access. Git write permission is limited to the
worker jobs in this workflow, though GitHub's token is repository-scoped.
No scheduled execution or general source queue is enabled.

## Limits and next steps

This protocol demonstrates at-most-one automatic submission for the fixed
task in an intact state branch. It cannot provide exactly-once execution at
the external provider: if a runner fails after submitting, the durable lease
blocks the task until reconciliation. Deleting or rewriting the branch can
invalidate this guarantee. Protect state refs and restrict writers before
production use; do not reinitialize a lost live state without explicit review.
The byte-derived reservation is a conservative heuristic, not a provider
billing guarantee. The pilot does not account for requests by other clients.

Next: review rights for real-source data (M3), implement versioned task
manifests, provider quota headers and persistent pause controls, authorized
reconciliation, independent validation, and a bounded scheduler (M6).
