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
            └── manifest.json
```

| Domain | Responsibility |
| --- | --- |
| Sources | External source identity, versions, provenance, usage rights and source-derived datasets. |
| Studies | Research questions, candidate sets, frozen experiment inputs, results and necessary evidence. |
| Canonical | Scientifically accepted knowledge and relationships (reserved). |
| Releases | Reproducible published snapshots (reserved). |

The reserved `canonical/` and `releases/` domains are not implemented. Do not create empty directories or speculative substructure. Use kebab-case for paths and preserve logical identifiers.

Source versions, studies, candidate sets and experiments have independent identities. Shared inputs belong to their owning domain and may be referenced by multiple experiments. Research results remain provisional until scientific review and acceptance; hierarchy does not establish prerequisite relationships.

## Manifest and integrity

The [root manifest](manifest.json) owns the release inventory and its source references. Each experiment owns its local `manifest.json`: artifact references, integrity and provenance. Local inventories are discovered without editing a global experiment registry.

- Register persistent data and retain stable identifiers and source provenance.
- Keep shared inputs in one location. Resolve registered paths and unambiguous aliases through the owning inventories.
- Prefer readable JSON. Preserve content and distinguish stored-file hashes from original source hashes. Retain original bytes or reversible encoding where required by integrity contracts.
- Retain only sufficient evidence for analysis, provenance and verification; avoid redundant snapshots and diagnostic records. Historical data is read-only and does not dictate future experiment contracts.
- Preserve licensing and attribution. Store raw data only when permitted. Rights evidence does not grant execution authorization.

Manifest `source_records` describe consolidated or omitted source documents, not additional files or executable aliases. Original source hashes are provenance metadata, not current storage integrity checks.

See the owning manifests for the actual inventory and the [Pipeline documentation](../pipeline/README.md#verify-offline) for verification. Implementation history and migration decisions belong in the corresponding pull requests.
