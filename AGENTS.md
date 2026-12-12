# Yggdrasil — Agent Instructions

These repository-wide guidelines apply to AI agents and developers. Read the relevant component README, actual implementation, contracts and tests before making changes. These instructions do not grant operational authority or replace reviewed contracts.

## Repository architecture

### Current boundaries

- [Atlas](README.md): `web/` is the TypeScript/React presentation layer; `map/` contains the synthetic demo input, `scripts/` converts it into `knowledge/graph.json`, and the web build consumes that graph. The graph contract is provisional.
- [Knowledge Pipeline](pipeline/README.md): `pipeline/` contains Python source acquisition, normalization, candidate retrieval, task preparation and validation. The [Auditor](pipeline/src/auditor/README.md) is a modular subsystem for scientific review, bounded execution and evidence verification.
- [Data manifest](data/manifest.json): `data/` holds source metadata, normalized data, candidates and research inputs. Protected journal refs retain experiment results. Research decisions are provisional; their integration into the canonical graph is not implemented. Do not treat demo data as academic evidence.

### Design rules

Use a domain-oriented modular monolith with MVC where appropriate. Organize by responsibility and domain before introducing technical layers. This is a target design principle, not a requirement to retrofit every existing module.

- Models and scientific protocols define contracts, invariants and domain behavior; keep them independent of UI, storage, transport and deployment.
- Controllers and entry points compose dependencies and delegate. Views render models and handle presentation; keep scientific or persistence logic out of views.
- Services orchestrate use cases; storage components handle persistence; adapters handle external systems and format boundaries. Configuration selects implementations and supplies parameters without embedding algorithms or granting trust.
- Dependencies point toward stable domain contracts; inject concrete infrastructure at composition boundaries. Avoid circular imports, import-time application I/O, global mutable state and production dependencies on tests.
- Keep reusable algorithms independent of particular providers, experiments, standards, geography and infrastructure. Put specialized behavior in explicit adapters, protocols or configuration where justified.
- Preserve Atlas, Pipeline/Auditor and data boundaries. Atlas consumes published graph contracts; it must not run research or interpret unapproved judgments as canonical knowledge. Keep data storage independent of executable pipeline layout.
- Prefer existing modules and simple interfaces. Add layers, packages or abstractions only for a demonstrated responsibility or dependency boundary; do not impose identical directory structures on Python and React.
- Colocate unit tests with the relevant subsystem using its established naming and discovery conventions; keep cross-component integration, architecture and reproducibility tests at the appropriate shared level. Do not move existing tests merely to match the target structure.

Before a change, identify the owning domain, affected contracts, dependencies, evidence and relevant checks. For example, adding a new inference provider belongs at the adapter/composition boundary; it must not require provider-specific branches in scientific decision logic or silently change execution authorization.

## Documentation

Write new or updated documentation in English, keeping it concise, current and verifiable; do not translate unrelated existing documents.

- [Root README](README.md) describes the project, local use, checks, release workflow and current limitations. [Pipeline README](pipeline/README.md) and [Auditor README](pipeline/src/auditor/README.md) describe their own responsibilities, interfaces, requirements, commands and limitations. Read them for exact commands rather than duplicating runbooks here.
- Use this file for shared architectural and work rules; use schemas, validators and configuration for machine contracts; use data manifests and protected refs for scientific evidence; use Git, PRs and the backlog for history and planned work.
- Update the current description instead of accumulating refactoring notes. Preserve significant historical references through exact revisions, evidence artifacts or verified durable archive refs; verify retention before removing a reference. Historical instructions and approvals are not current authority.
- Add a README or separate documentation directory only when an independently useful component or audience needs it. Prefer relative repository links and stable external references; never expose secrets, private project links or machine-specific paths.
- Module docstrings describe enduring responsibilities, e.g. "Validate pinned research inputs." Avoid ticket numbers, experiment names, schema versions and creation history in general-purpose docstrings. Specialized contracts may document their exact format; preserve essential safety constraints at the relevant function or contract.

## Data and research integrity

- Keep source acquisition, normalization, candidate hypotheses, research judgments, approved canonical knowledge and releases conceptually separate. A hierarchy is not a prerequisite graph; candidate similarity and model agreement are not scientific acceptance.
- Preserve stable identities, original source codes, versions, provenance, attribution, licensing and reviewable evidence. Verify rights before new acquisition, use or publication; do not imply that pinned external sources are independently archived.
- For new or deliberately revised universal JSON contracts, use a neutral kebab-case `schema` and separate positive integer `version` (e.g. `{"schema": "experiment-profile", "version": 1}` as a naming example, not a supported payload). Validate the supported name/version pair strictly; reject unknown versions, strings and booleans as version values. Do not include project, ticket, provider or experiment names in universal schema names.
- Preserve explicitly supported historical formats (e.g. `source-rights-v1`) through version-aware readers or adapters. Never rewrite pinned historical bytes, normalize them before existing hash verification, change historical digest algorithms or weaken lineage or authorization. Distinguish raw SHA-256 from Git blob digests according to the existing contracts. Hashes establish byte integrity, not scientific correctness.
- Keep scientific protocol, source-rights evidence, experiment profile, infrastructure and owner approval independently reviewed and bound to the exact inputs and revision. Configuration, historical approvals, event payloads and successful offline checks do not authorize execution.
- Live inference, network reconstruction and protected journal writes require separate applicable reviewed owner authorization. The current auditor permits no paid fallback. Never disclose credentials or publish restricted material. Follow the Auditor README and fail closed on ambiguous outcomes. Never replay a consumed claim or reset history to retry an uncertain operation.
- Keep provisional results out of canonical knowledge until explicitly approved through a separate scientific process. Publish only permitted evidence and safe metadata; do not publish raw inference prompts, responses or secrets.

## Changes and verification

- Work within the agreed ticket scope. Establish a short plan and acceptance criteria; report progress, unresolved risks and any scope change before expanding work. Do not split small tasks solely to reduce their estimate.
- Use existing validation, test and build commands from the relevant READMEs and [workflows](.github/workflows/). Prefer deterministic offline checks with isolated fixtures and explicit dependencies. Report actual results and unrun checks; never imply that CI or inference ran when it did not.
- Follow current code style and configured tools. A unified lint/format standard and Python test-runner migration are planned, as are universal contract migration, generalized review and lifecycle-based data storage. Do not assume these are implemented or perform them as incidental cleanup. Exclude immutable, byte-pinned and generated evidence from automatic formatting; update affected current reviewed pins only through an authorized change.
- Follow the root README release rules: one technical ticket, one PR into `dev`, one squash commit after owner approval. Include the ticket ID, concise scope and actual verification in the PR. Mark Done only after confirmed merge and acceptance. Keep `main` for approved releases; do not bypass protections or modify unrelated files.
