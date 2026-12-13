# Data

Permanent storage for source-derived datasets and research evidence, independent of the tools that produce or consume them. Data is organized by owning domain rather than global processing stages.

## Domain model and layout

```text
data/
├── README.md
├── manifest.json
├── sources/
│   └── {source-id}/{source-version}/
│       ├── raw/          (when available and distributable)
│       └── normalized/
└── studies/
    └── {study-id}/
        ├── candidates/{candidate-set-id}/
        └── experiments/{experiment-id}/
```

| Domain | Responsibility |
| --- | --- |
| Sources | External source identity, versions, provenance, usage rights and source-derived datasets. |
| Studies | Research questions, candidate sets, frozen experiment inputs and research evidence. |
| Canonical | Scientifically accepted knowledge and relationships (reserved). |
| Releases | Reproducible published snapshots (reserved). |

The reserved `canonical/` and `releases/` directories are not implemented or created yet. Do not introduce empty directories or speculative substructure. Use kebab-case for physical paths; preserve existing logical identifiers.

Source versions and candidate sets have independent identities. A study may compare multiple source versions, a source against a pinned knowledge graph, or investigate the graph itself. These are architectural possibilities, not currently supported universal auditor contracts. The current [Auditor](../pipeline/src/auditor/README.md) executes a bounded alignment method; the [Pipeline](../pipeline/README.md) handles acquisition, normalization and task preparation.

Source data may inform several studies. Research results remain provisional until scientific review and acceptance; publication fixes a reproducible state. Hierarchy is not a prerequisite graph. No model decision is automatically accepted.

## Manifest and integrity

The [manifest](manifest.json) is the current machine-readable inventory: pinned external exports, generated datasets, evidence, research input and output records and implementation hashes. The manifest links dependencies through identifiers and records current and historical paths. It is not a store of scientific judgments.

- Preserve source versions, original paths, historical identifiers, JSON content and original provenance. Retain exact bytes where required by existing trust contracts.
- Register persistent data in the manifest. [Path resolution](../pipeline/src/data_paths.py) maps exact registered aliases to current paths; callers still verify independently pinned bytes. Temporary manifest-free fixtures use explicit local paths.
- Store identical shared inputs once. Do not rewrite pinned historical profiles or infrastructure merely to change paths.
- Historical pilot evidence is read-only and does not dictate future experiment contracts. Retain the minimum sufficient results, method, final execution state, consumed approval and provenance. Intermediate journal snapshots, duplicate receipts and duplicate attempt state are excluded when their content is already retained. Manifest `source_records` describe omitted or consolidated historical documents and their original hashes; these are provenance records, not additional files or executable aliases.
- Historical pilot evidence may be formatted as readable two-space JSON. The manifest's `sha256`, `git_blob_sha256` and `size_bytes` describe stored bytes. A `historical_encoding` record preserves the original byte hashes and size; `json-spaced-v1` reconstructs them by preserving every JSON token verbatim, removing whitespace outside strings and inserting one ASCII space after each comma and colon, with no trailing newline; `json-compact-lf-v1` joins the original JSON tokens without spaces and appends one LF. The offline inventory test verifies both representations. This is archival formatting, not a change to live execution serialization or a new trust anchor.
- Keep generated filenames and stage names stable for historical v0.1 reconstruction.
- Preserve provenance, attribution and licensing; recheck rights for new uses. Source rights do not authorize a new experiment or blanket redistribution. Hashes establish byte integrity, not scientific correctness.

See [offline verification](../pipeline/README.md#verify-offline) for inventory, manifest and data checks, and [network reconstruction](../pipeline/README.md#reconstruct-network) for explicitly approved reconstruction.

## Current data and limitations

- [Learning Commons v1.17.0](sources/learning-commons/v1.17.0/): pinned external node and relationship exports, selected normalized mathematics framework metadata and hierarchy for WA, VA and CCSS, and [historical source-rights evidence](sources/learning-commons/v1.17.0/wa-va-lc-v1.17.0.json). Full raw exports and statement descriptions are not stored. Version metadata and external dataset references currently reside in the global manifest; a domain-local source registry and generalized contracts are not yet implemented.
- [WA/VA mathematics study](studies/wa-va-math/): the v0.1 candidate set includes prepared tasks and its protocol; the two v2 experiment directories contain frozen profiles, infrastructure, task packets and rights evidence. Their identical v2 protocol is stored once in the first experiment and resolved through historical path aliases.
- The v2 experiments retain terminal journal state and consumed authorization under `evidence/`; experiment 002 also retains the published result bundle. All reservation and claim fields are included in terminal state; receipt content is included in the published bundle. Historical hashes and origins are retained without duplicate snapshots. Archived authorization is evidence only, not a launch configuration. Original journals remain protected: Batch 01 closed with unknown outcome; Batch 02 finalized 12 provisional decisions from three models. Both journals retain their histories and reservations. See [PR #6](https://github.com/getDimaMal/yggdrasil/pull/6), [archived trials](https://github.com/getDimaMal/yggdrasil/tree/archive/ygg-046-pre-cleanup) and [archived pilot history](https://github.com/getDimaMal/yggdrasil/tree/archive/ygg-046-pilot-history) for historical evidence, not execution instructions. The [historical pilot workflow](../.github/workflows/wa-va-math-v2.yml) is bound to the completed Batch 02 profile and specific review branch, not a reusable launch configuration. Independent historical verification remains pending.
- [Earlier v1 engineering pilot](studies/wa-va-math/experiments/pilot-v1/): retains the legacy profile, method, source rights, preparation and model configuration, 32 preliminary source-based AI judgments, four baseline results, eight additional live results and the provisional comparison and assessments. The shared v0.1 primary task packet remains in the candidate set. Methodology and related reviews are consolidated into read-only JSON documents. The baseline pilot snapshot contains every original attempt; the terminal journal and published result contain the reservation, claim and receipt content. Duplicate attempt state, SQLite, synthetic diagnostics, obsolete infrastructure and superseded drafts are omitted. Legacy schema versions and conflicting historical paths are identified by origin commit and blob, not interchangeable path aliases. Historical records are read-only and are not valid current execution profiles. No raw source exports, raw provider responses or credentials are archived. All outputs remain provisional; no accepted labels or population accuracy claims.
- No canonical graph integration or release publication is implemented here.
