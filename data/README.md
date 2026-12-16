# Data

Permanent storage for source-derived datasets and research evidence, independent of the tools that produce or consume them. Data is organized by owning domain rather than global processing stages.

## Domain model and layout

```text
data/
├── README.md
├── sources/
│   ├── sources.json
│   ├── source-versions.json
│   ├── source-version-relationships.json
│   └── {source-id}/{source-version}/
│       ├── raw/          (when available and distributable)
│       └── normalized/{academic-edition}/
│           ├── academic-items.json
│           └── academic-relationships.json
└── studies/
    └── {study-id}/
        ├── candidates/{candidate-set-id}/
        └── experiments/{experiment-id}/
```

| Domain | Responsibility |
| --- | --- |
| Sources | External source identity, versions, provenance, usage rights and source-derived datasets. |
| Studies | Research questions, candidate sets, frozen experiment inputs, results and necessary evidence. |
| Canonical | Scientifically accepted knowledge and relationships (reserved). |
| Releases | Reproducible published snapshots (reserved). |

The reserved `canonical/` and `releases/` domains are not implemented. Do not create empty directories or speculative substructure. Use kebab-case for paths and preserve logical identifiers.

Source versions, studies, candidate sets and experiments have independent identities. Shared inputs belong to their owning domain and may be referenced by multiple experiments. Research results remain provisional until scientific review and acceptance; hierarchy does not establish prerequisite relationships.

## Source collections

The three shared registries describe publishers and providers, their releases and editions, and upstream-to-downstream provenance. Each acquired release owns its raw inputs and normalized output. Embedded academic editions occupy separate partitions within that release. A direct acquisition from a publisher has its own output.

The layout defines where future acquisitions belong. The [array contracts](../pipeline/src/core/data_contract/README.md#array-formats) do not populate the registries or register paths for experiment use. The release label in the path is independent of the array format version.

## Manifest and integrity

Each finalized experiment owns its local `manifest.json`: artifact references, integrity and provenance. No root or source manifest is used. Experiment path resolution rejects unregistered paths, except explicitly pinned inputs in an admitted active experiment.

- Register persistent data and retain stable identifiers and source provenance.
- Keep shared inputs in one location. Resolve registered paths and unambiguous aliases through the owning inventories.
- Prefer readable JSON. Preserve content and distinguish stored-file hashes from original source hashes. Retain original bytes or reversible encoding where required by integrity contracts.
- Retain only sufficient evidence for analysis, provenance and verification; avoid redundant snapshots and diagnostic records. Historical data is read-only and does not dictate future experiment contracts.
- Preserve licensing and attribution. Store raw data only when permitted. Rights evidence does not grant execution authorization.

Use fresh experiment IDs; do not reuse retired proof-of-concept identities. Original source hashes are provenance metadata, not current storage integrity checks.

See the owning manifests for the actual inventory and the [Pipeline documentation](../pipeline/README.md#verify-offline) for verification. Implementation history and migration decisions belong in the corresponding pull requests.
