# Yggdrasil

Yggdrasil aims to build a versioned academic knowledge graph from diverse
educational sources. **v0.1 is a reproducible research pilot**, not the
canonical graph or a production AI service.

The pilot uses Learning Commons v1.17.0 mathematics metadata (Washington,
Virginia and Common Core), compares Washington and Virginia requirements, and
retains provisional model judgments. No semantic label has been accepted.

| Directory | Purpose |
|---|---|
| [pipeline/src](pipeline/src) | Source acquisition, matching, review preparation, validation |
| [pipeline/tests](pipeline/tests) | Regression and evidence integrity tests |
| [data](data) | Versioned source metadata, rankings, tasks and scientific reviews |
| [.github/workflows](.github/workflows) | One read-only verification workflow |

Start with [pipeline instructions](pipeline/README.md), [data manifest](data/manifest.json)
and [roadmap](ROADMAP.md). The existing [project task](YGGDRASIL_TASK.md)
remains unchanged.

Current verification works without Git history or AI credentials; a squash
merge is supported. Full source regeneration requires the pinned external
exports. No application or canonical graph is included in this release.
