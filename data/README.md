# Data

Source-derived datasets and research evidence, organized by ownership.

## Layout

```text
data/
├── README.md
├── sources/
│   ├── source-versions.json
│   ├── source-version-relationships.json
│   └── {source-key}-{release-label}/
│       ├── raw/
│       └── normalized/{academic-edition}-vN/
│           ├── manifest.json
│           ├── academic-items.json
│           └── academic-relationships.json
└── studies/
    └── {study-id}/
        ├── candidates/{candidate-set-id}/
        └── experiments/{experiment-id}/
```

- Sources: two shared [versioned arrays](../pipeline/src/core/data_contract/README.md#format-versioning) for source versions, raw-file descriptors, rights and provenance. Both are empty; the source acquisition and reader API is available, but no real releases have been registered or acquired. Normalized publication is not implemented.
- Releases own raw inputs and normalized academic editions; the registry excludes experiment paths. The normalized layout is reserved for versioned publication.
- Studies: research questions, candidate sets, frozen experiments and provisional evidence.
- Canonical knowledge and reproducible releases: reserved domains; create directories when needed.
- Use kebab-case domain keys and preserve independent stable identities.

## Source registry paths

- `SourceVersion.sourceKey` is a stable kebab-case key (e.g. `learning-commons`). Select the exact original release via `SourceVersion.id` or `(source_key, release)`; never select the latest implicitly.
- Flat release directory: `learning-commons-v1.17.0`. Use portable lowercase original release labels (alphanumeric segments separated by dots/hyphens); reject collisions between different key/release pairs. Do not recover identities by splitting directory names. Other original labels remain valid registry metadata but cannot resolve paths.
- `SourceService.resolve_version_path(source_key, release)` resolves without creating directories. Each version lists the raw-relative file path, exact HTTPS URL and SHA-256 pin; registry records imply neither data availability nor redistribution rights.

## Manifest and integrity

- Each finalized experiment owns its local `manifest.json`. The reserved normalized dataset manifest will pin the selected inputs and processing implementations; it is not implemented. No root or raw-source manifest is used.
- Keep shared inputs in one location. Resolve only registered paths and unambiguous aliases, except explicitly pinned inputs in admitted active experiments.
- Preserve original bytes, provenance and distinct stored-file and source hashes. Retain historical evidence read-only.
- Keep necessary evidence, licensing and attribution. Store raw data only when permitted. Unknown rights do not grant permission.
- Use fresh experiment IDs. Rights evidence does not grant execution authorization.
- Research results require scientific review and acceptance. Structural relationships do not establish prerequisites.

See [Pipeline verification](../pipeline/README.md#verify-offline).
