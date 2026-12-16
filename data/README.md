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
│   └── {source-key}/{release-label}/
│       ├── raw/
│       └── normalized/{academic-edition}/
│           ├── academic-items.json
│           └── academic-relationships.json
└── studies/
    └── {study-id}/
        ├── candidates/{candidate-set-id}/
        └── experiments/{experiment-id}/
```

- Sources: three shared registries of source identity, versions, rights and provenance. The [array contracts](../pipeline/src/core/data_contract/README.md#format-versioning) use explicit format version 1. All three registries are present and initially empty; no source is acquired yet.
- Each acquired release owns its raw inputs and normalized academic editions; the source registry does not register experiment paths.
- Studies: research questions, candidate sets, frozen experiments and provisional evidence.
- Canonical knowledge and reproducible releases are reserved domains. Create directories only when needed.
- Use kebab-case domain keys and preserve independent stable identities.

## Source registry paths

- A stable kebab-case source key, such as `learning-commons`, determines `Source.id` through `SourceService.create_source_id`. Select the exact original release label through `SourceVersion.id`; never infer the latest release.
- Use the original release label as its directory name (for example `v1.17.0`) when it is a portable lowercase name with alphanumeric segments separated by dots or hyphens. Other labels remain valid registry values but cannot resolve a directory. Define a path mapping or independent snapshot numbering only when an actual source requires it.
- `SourceRegistryService.resolve_version_path(source_key, release)` resolves a registered owner's directory without creating it. Registry records do not imply that raw or normalized data exist or may be redistributed.

## Manifest and integrity

- Each finalized experiment owns its local `manifest.json`. No root or source manifest is used.
- Keep shared inputs in one location. Resolve only registered paths and unambiguous aliases, except explicitly pinned inputs in admitted active experiments.
- Preserve original bytes, provenance and distinct stored-file and source hashes. Retain historical evidence read-only.
- Keep necessary evidence, licensing and attribution. Store raw data only when permitted. Unknown rights do not grant permission.
- Use fresh experiment IDs. Rights evidence does not grant execution authorization.
- Research results require scientific review and acceptance. Structural relationships do not establish prerequisites.

See [Pipeline verification](../pipeline/README.md#verify-offline).
