# Historical pipeline experiments

These files are retained as research evidence, not supported automation.
GitHub Actions only discovers workflow definitions under the repository's
`.github/workflows/` directory; the archived definitions are intentionally
outside it. Do not copy them back or manually activate old API/secret/state
paths without a separate design and rights review.

## Supported v0.1 path

- Release manifest and persisted metadata: `../releases/v0.1/`.
- Verification: `../verify_release_manifest.py`, `../verify_release_layout.py`,
  `../test_scientific_review.py`; the single active knowledge workflow is
  `.github/workflows/knowledge-release-v01.yml`.
- Source rebuild: `../learning_commons_frameworks.py`, `../wa_va_matching.py`,
  `../wa_va_review_packet.py` and their dependency modules. Use pinned data
  and generator revisions from the manifest. No inference required.
- AI evidence: `../audits/` and the scientific report. All labels are provisional.

## Retained experimental modules

Source probes, workbook extraction, WA/CCSS retrieval benchmarks, encrypted
evidence preparation, paid-provider prototype, Groq smoke/access diagnostics,
synthetic queues, Git checkpoint and SQLite journal experiments, the one-shot
four-pair live pilot, queue controls and release-freeze/migration helpers remain
in place to preserve imports, tests and provenance. They are not supported
production jobs. Some historical workflows require credentials, ephemeral
artifacts or write permissions; these are not dependencies of v0.1 verification.

The archive index records exact bytes, original paths and the migration's
source commit. No original workflow content is rewritten. Keep the historical
baseline commit reachable (avoid deleting all refs to it after a squash merge).
The existing application workflows are not part of this consolidation.
