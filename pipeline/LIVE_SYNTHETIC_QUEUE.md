# Bounded live synthetic queue v1

This pilot connects the verified queue/checkpoint implementation to Groq's
`openai/gpt-oss-120b` provider for the three original synthetic pairs already
used in the mock manifest. It never loads real academic standards.

## Activation and isolation

- Ordinary pushes execute offline regressions only.
- The designated activation commit on the feature branch starts the first
  batch on the first workflow attempt only.
- The first batch permits at most two requests. A second batch is allowed
  only after two successful provisional results, with no held attempt.
  The second runner observes a 65-second cooldown before at most one request.
- The read-only restore has no Groq key and does not submit requests.
- State is separate: `state/auditor-queue-groq-v1`. Initialization must be
  explicit. Never recreate lost state or rewrite this branch to replay tasks.

## Quota policy

Local limits: 3 requests and 15,000 reserved tokens per UTC day; 2 requests
and 7,500 reserved tokens per rolling minute. The request-size-plus-output
reservation is conservative but heuristic, not a tokenizer or hard billing
guarantee. The fixed manifest also limits the pilot to three attempted tasks
over its lifetime if state remains intact. The account was previously
confirmed as Free by the owner, not by independent billing verification.

Groq documents x-ratelimit-remaining-requests as daily request allowance
and x-ratelimit-remaining-tokens as per-minute token allowance. Both are
required after the first result before any subsequent request. Insufficient
or missing headers, 429, a held lease, invalid output or unknown outcome
stop the queue. No automatic retry, stale-header override or provider fallback.
The local limits are not organization-wide: other callers can consume capacity.

Reference: https://console.groq.com/docs/rate-limits

## Limitations

This is not scheduled production execution. Mock operator controls are not
enabled for live quota overrides. The pilot does not yet implement a verified
quota reset observation or authorized reconciliation of orphaned leases.
State refs are not yet protected against administrative rewriting/deletion.
Workflow write credentials are repository-scoped; the model has no tools or
repository write access. Real-source licensing and data handling gates remain
closed. Synthetic classification results are provisional, not canonical
graph changes or evidence of real-world model accuracy.
