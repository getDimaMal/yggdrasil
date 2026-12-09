# AI Analytical Auditor — pilot

Current project direction: see [ROADMAP.md](ROADMAP.md). The paid OpenAI pilot is optional and remains disabled; the next provider pilot targets Groq Free using synthetic inputs.

The algorithmic matcher remains independent of the language model. The new
auditor consumes hash-verified review tasks, not the canonical academic graph.
It emits provisional judgments only; no nodes are merged, added or deleted.

## Automatic verification

Pushes to the feature branch affecting auditor files run unit tests and a
four-pair dry run on the frozen WA/VA sample. No OpenAI API requests are made.
The dry run verifies source descriptions in memory and exports hashes and
request sizes, not source text. The artifact expires after 14 days.

## Live pilot (disabled unless explicitly authorized)

1. Verify dataset and download-specific permission to process the selected
   source statements using an external API AND to publish the generated
   decisions as artifacts in this public repository. Row-level license
   metadata alone is not the catalog verification. Do not activate otherwise.
2. Create a dedicated OpenAI API project and restricted key with access to
   the Responses endpoint. Set project usage alerts and review model pricing.
3. Create a GitHub environment named ai-auditor-pilot and add OPENAI_API_KEY
   as an environment secret. Set AUDITOR_RIGHTS_APPROVAL as an environment
   variable only after step 1, with value WA-2026_VA-2023_API_AND_OUTPUT_APPROVED.
   Restrict deployments to the intended branch and configure review
   protection if available. Do not paste the key into chat or a commit.
4. Review the workflow before enabling workflow_dispatch. GitHub requires
   the workflow on the default branch for the documented manual trigger.
   The current feature branch is deliberately not merged into main.
5. Manually select the feature branch, mode live, offset 0, limit 4.
   The first four pairs overlap the previous AI review intentionally;
   compare decisions before spending on the remaining sample.

## Limits and output

- gpt-6.1-terra (model alias; response model recorded; not immutable snapshot).
- At most eight pairs per invocation; 1,600 output tokens per request;
  request bodies limited to 64,000 bytes, estimated cost guard $0.65.
  The byte-based estimate is heuristic, not a hard billing guarantee.
- store=false requests application state not be retained; normal API abuse
  monitoring retention can still apply. No retries, no tools, no model access
  to secrets, no direct write permission.
- Any invalid output, refusal or transport failure stops the batch.
  Already validated decisions are exported on failure as provisional results.
  A rerun may repeat paid requests; check partial results first.
- The schema checks relation, grade comparison, rationale, component lists
  and evidence identifiers. It cannot establish semantic truth; an original
  source-text copying check is limited and is not a copyright guarantee.
- Source references and payload hashes are retained, not source statements.
- Artifact inputs are temporary. Rebuild or migrate the frozen inputs to
  approved durable storage before expiration (December 23, 2026).
- Automated queue advancement, persistent checkpoint/deduplication across
  runs and independent adjudication are not implemented in this pilot.

References:
https://developers.openai.com/api/docs/models/gpt-6.1-terra
https://developers.openai.com/api/docs/guides/structured-outputs
https://developers.openai.com/api/docs/guides/your-data
https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow
