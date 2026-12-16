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

- Sources: two shared [versioned arrays](../pipeline/src/core/data_contract/README.md#format-versioning) for source versions, raw-file descriptors, rights and provenance. The registry contains the pinned Learning Commons v1.17.0 export; no release relationships are asserted. Original files have not yet been acquired in this pilot. Normalized publication is not implemented.
- Local raw inputs are Git-ignored by default; do not force-add originals without independent redistribution and storage-size review.
- Releases own raw inputs and normalized academic editions; the registry excludes experiment paths. The normalized layout is reserved for versioned publication.
- Studies: research questions, candidate sets, frozen experiments and provisional evidence.
- Canonical knowledge and reproducible releases: reserved domains; create directories when needed.
- Use kebab-case domain keys and preserve independent stable identities.

## Source registry paths

- `SourceVersion.sourceKey` is a stable kebab-case key (e.g. `learning-commons`). Select the exact original release via `SourceVersion.id` or `(source_key, release)`; never select the latest implicitly.
- Flat release directory: `learning-commons-v1.17.0`. Use portable lowercase original release labels (alphanumeric segments separated by dots/hyphens); reject collisions between different key/release pairs. Do not recover identities by splitting directory names. Other original labels remain valid registry metadata but cannot resolve paths.
- `SourceService.resolve_version_path(source_key, release)` resolves without creating directories. Each version lists the raw-relative file path, exact HTTPS URL and SHA-256 pin; registry records imply neither data availability nor redistribution rights.

### Registered and pending pilot inputs

- **Learning Commons v1.17.0**: `nodes.jsonl` and `relationships.jsonl` retain the historical [independently verified pins](https://github.com/getDimaMal/yggdrasil/blob/05326e7f555aa2e8e2722f79f8ee763290fa450c769df483fbc500c888f82571/data/manifest.json). The [licensing framework](https://docs.learningcommons.org/knowledge-graph/resources/license) and [Terms of Use](https://learningcommons.org/terms-of-use/) apply to the exact content; no uniform redistribution license has been established. The CLI requires explicit local rights review before acquisition.
- **Washington OSPI, 2026 Mathematics Learning Standards**: [official PDF](https://ospi.k12.wa.us/sites/default/files/2026-08/wa-learning-standards-mathematics.pdf), adopted June 18, 2026. Its legal notice specifies CC Attribution except where noted. Preserve the document's attribution and exceptions. Pending independent SHA-256 and exact-byte size check; do not register an unverified descriptor. To fingerprint on the owner's machine, after rights review:

```sh
pdf=$(mktemp)
status=$(curl --fail --silent --show-error --proto '=https' --max-time 120 \
  --max-filesize 536870912 --header 'Accept-Encoding: identity' \
  --output "$pdf" --write-out '%{http_code}' \
  'https://ospi.k12.wa.us/sites/default/files/2026-08/wa-learning-standards-mathematics.pdf') &&
  [ "$status" = 200 ] && file "$pdf" && shasum -a 256 "$pdf" && wc -c < "$pdf"
rm -f "$pdf"
```

- Virginia 2023 standards are not admitted under the current [VDOE web policy](https://www.doe.virginia.gov/about-vdoe/web-policies) without separately confirmed permission. No source-version relationship is inferred from partial overlap or subject similarity.

## Manifest and integrity

- Each finalized experiment owns its local `manifest.json`. The reserved normalized dataset manifest will pin the selected inputs and processing implementations; it is not implemented. No root or raw-source manifest is used.
- Keep shared inputs in one location. Resolve only registered paths and unambiguous aliases, except explicitly pinned inputs in admitted active experiments.
- Preserve original bytes, provenance and distinct stored-file and source hashes. Retain historical evidence read-only.
- Keep necessary evidence, licensing and attribution. Store raw data only when permitted. Unknown rights do not grant permission.
- Use fresh experiment IDs. Rights evidence does not grant execution authorization.
- Research results require scientific review and acceptance. Structural relationships do not establish prerequisites.

See [Pipeline verification](../pipeline/README.md#verify-offline).
