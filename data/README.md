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

- Sources: three shared [format-v1 arrays](../pipeline/src/core/data_contract/README.md#format-versioning) for identities, versions, rights and provenance. All are initially empty; no acquisition yet.
- Releases own raw inputs and normalized academic editions; the registry excludes experiment paths.
- Studies: research questions, candidate sets, frozen experiments and provisional evidence.
- Canonical knowledge and reproducible releases: reserved domains; create directories when needed.
- Use kebab-case domain keys and preserve independent stable identities.

## Source registry paths

- Stable kebab-case key (e.g. `learning-commons`) → `Source.id` via `SourceService.create_source_id`. Select the exact original release via `SourceVersion.id`, never the latest implicitly.
- Use portable lowercase original labels (alphanumeric segments separated by dots/hyphens, e.g. `v1.17.0`) as directories. Other labels remain valid in the registry but cannot resolve paths; defer mapping and snapshot numbering until needed.
- `SourceRegistryService.resolve_version_path(source_key, release)` resolves without creating directories. Registry records imply neither data availability nor redistribution rights.

## Manifest and integrity

- Each finalized experiment owns its local `manifest.json`. No root or source manifest is used.
- Keep shared inputs in one location. Resolve only registered paths and unambiguous aliases, except explicitly pinned inputs in admitted active experiments.
- Preserve original bytes, provenance and distinct stored-file and source hashes. Retain historical evidence read-only.
- Keep necessary evidence, licensing and attribution. Store raw data only when permitted. Unknown rights do not grant permission.
- Use fresh experiment IDs. Rights evidence does not grant execution authorization.
- Research results require scientific review and acceptance. Structural relationships do not establish prerequisites.

See [Pipeline verification](../pipeline/README.md#verify-offline).
