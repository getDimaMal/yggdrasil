# Knowledge Pipeline v0.1

A small reproducible WA-2026 / VA-2023 mathematics research release candidate.
The current tree contains only the working import, matching, task generation,
verification, relevant tests and scientific data. Historical experimental
workflows and unused prototypes are retained in Git history, not copied into
the working tree. No new provider calls are enabled or needed for v0.1.

## Run and verify

Python 3.12 standard library only; use a SHA-256 Git checkout with access to
the pinned baseline commit specified by `releases/v0.1/manifest.json`.

From the repository root:

```sh
python -m unittest discover -s pipeline -p 'test_*.py' -v
python pipeline/verify_release_manifest.py
python pipeline/verify_release_data.py
python pipeline/test_scientific_review.py
```

Rebuild the seven frozen metadata outputs from the pinned source exports:

```sh
mkdir -p /tmp/yggdrasil-v01
python pipeline/learning_commons_frameworks.py --output /tmp/yggdrasil-v01/frameworks
python pipeline/wa_va_matching.py --case /tmp/yggdrasil-v01/frameworks/framework_nodes.json --output /tmp/yggdrasil-v01/matching
python pipeline/wa_va_review_packet.py --case /tmp/yggdrasil-v01/frameworks/framework_nodes.json --edges /tmp/yggdrasil-v01/frameworks/hierarchy_edges.json --matching /tmp/yggdrasil-v01/matching --output /tmp/yggdrasil-v01/review
python pipeline/verify_release_manifest.py --generated-root /tmp/yggdrasil-v01
```

## Data and scope

- `releases/v0.1/`: manifest, seven versioned metadata datasets, unresolved
  scientific review report.
- `audits/`: preserved preliminary AI judgments and attributed Groq snapshot.
- `source_rights/`: frozen rights record.
- `ROADMAP.md`: release gates and future milestones.

Raw source exports remain external, pinned by SHA-256; original statements
are not redistributed. Four real pilot comparisons remain provisional.
Historical provider integration and journal implementations can be inspected
at the manifest's baseline commit, and are deliberately absent from current
operational code. Retain baseline history when merging: prefer a history-
preserving merge, or preserve the exact baseline with a durable ref before
a squash merge and branch deletion. No canonical graph modification.

R06 verifies exact reconstruction with the reduced current implementation.
