# Data

Source-derived datasets and research evidence, organized by ownership.

## Layout

```text
data/
├── README.md
├── sources/
│   ├── sources.json
│   ├── source-versions.json
│   ├── source-version-relationships.json
│   └── {source-id}/{source-version}/
│       ├── raw/
│       └── normalized/{academic-edition}/
│           ├── academic-items.json
│           └── academic-relationships.json
└── studies/
    └── {study-id}/
        ├── candidates/{candidate-set-id}/
        └── experiments/{experiment-id}/
```

- Sources: shared registries of source identity, versions, rights and provenance.
- Each acquired release owns its raw inputs and normalized academic editions. The [array contracts](../pipeline/src/core/data_contract/README.md#format-versioning) define future collections. They do not populate the registries or register experiment paths.
- Studies: research questions, candidate sets, frozen experiments and provisional evidence.
- Canonical knowledge and reproducible releases are reserved domains. Create directories only when needed.
- Use kebab-case paths and preserve independent stable identities.

## Manifest and integrity

- Each finalized experiment owns its local `manifest.json`. No root or source manifest is used.
- Keep shared inputs in one location. Resolve only registered paths and unambiguous aliases, except explicitly pinned inputs in admitted active experiments.
- Preserve original bytes, provenance and distinct stored-file and source hashes. Retain historical evidence read-only.
- Keep necessary evidence, licensing and attribution. Store raw data only when permitted. Unknown rights do not grant permission.
- Use fresh experiment IDs. Rights evidence does not grant execution authorization.
- Research results require scientific review and acceptance. Structural relationships do not establish prerequisites.

See [Pipeline verification](../pipeline/README.md#verify-offline).
