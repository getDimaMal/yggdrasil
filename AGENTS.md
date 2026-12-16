# Yggdrasil — Agent Instructions

These guidelines define repository-wide engineering principles for AI agents and developers. Follow the relevant module documentation, implementation and contracts when working within a specific module.

## 1. Architecture

### Module Organization

- Follow a domain-oriented modular monolith architecture with recursive functional decomposition.
- Organize code by functional responsibility rather than technical type.
- Keep related models, views, controllers, services and tests within their owning module.
- Decompose complex modules into nested functional modules when necessary.
- Introduce additional layers, directories and abstractions only when justified by actual complexity.
- Keep shared foundational components independent of application-specific functionality.

### Dependencies & Composition

- Circular dependencies are prohibited.
- Sibling functional modules must not depend directly on each other.
- Nested modules must not depend on their parent's implementation.
- Compose interacting modules at their nearest common ownership level, such as an application, page or parent module.
- Communicate through explicit contracts, parameters and injected dependencies.
- Prefer a single primary service as the public interface of each functional module. Keep implementation details private. Expose additional services, models and contracts only when they represent distinct, justified responsibilities.
- Place shared functionality at the nearest common ownership level. Keep global foundations domain-independent.
- Prefer module isolation, cohesion and simplicity over eliminating incidental duplication.
- Extract shared abstractions only when they represent a stable common responsibility.
- Maintain a single authoritative implementation of shared contracts and domain invariants.
- Each processing stage owns the correctness of its output contract. Downstream consumers validate their input contracts without duplicating upstream transformations or validation logic.

### Local Architecture

Apply MVC and complementary architectural patterns within functional modules as appropriate.

| Component | Responsibility |
|---|---|
| Models | Domain state, behavior and invariants |
| Views | Presentation and user interaction |
| Controllers | Input handling and delegation |
| Services | Use cases and application logic |
| Storages | Data persistence and retrieval |
| Adapters | Integration with external systems |
| Protocols | Formalized interaction or processing rules |
| Configuration | Parameters and implementation selection |
| Tests | Behavior and contract verification |

- Keep domain logic independent of presentation, persistence, transport and deployment.
- Compose dependencies explicitly at the appropriate ownership boundary.
- Separate reusable algorithms from specific configurations and environments.
- Avoid hidden side effects and unnecessary global state.
- Do not require every module to contain every architectural layer.
- Respect language and ecosystem conventions without imposing identical directory structures across technologies.

### Naming Conventions

- Use clear, concise and semantically meaningful names that reflect responsibility.
- Prefer established domain terminology and use it consistently across modules.
- Avoid vague names, unnecessary abbreviations and redundant context.
- Name modules by their functional responsibility and files by their responsibility within the module.
- Prefer singular names for functional modules that represent a domain or capability. Use plural names for directories that group files of the same kind, such as `tests/`, `models/` and `protocols/`.
- Group small, closely related models in `<domain>_models.py`; extract standalone `<entity>_model.py` files when complexity warrants it. Do not require one file per class.
- Name functions and methods by their behavior; name types and entities by the concepts they represent.
- Avoid names tied to temporary implementations, tickets, refactoring history or incidental technical details.
- Use technical and architectural suffixes only when they accurately describe a component's role. In Python, use `_service.py`/`Service`, `_storage.py`/`Storage`, `_adapter.py`/`Adapter` and `_controller.py`/`Controller` for those roles; use `_model.py` for domain models or pure invariants. Omit implementation qualifiers when there is only one implementation and the role is unambiguous.
- Follow language and ecosystem naming conventions consistently. In Python, use `snake_case` for directories, modules, functions and methods; `PascalCase` for classes; and a leading underscore for private helpers.
- Match primary class names to module names (`experiment_service.py` → `ExperimentService`). Use descriptive verb-based operation names; avoid repeating the owning component's name in each method.
- Prefer classes when a component owns dependencies, state or a coherent interface. Keep pure local helpers in their owning module; extract `<owner>_utils.py` only for genuinely shared utility functions.
- Name test files after their corresponding production modules and test cases after the behavior being verified.

## 2. Documentation

- Write documentation in English.
- Organize documentation recursively according to functional module boundaries.
- Keep documentation concise, current and proportional to module complexity.
- Prefer short bullet lists for module README notes; use prose only when needed to explain behavior or rationale.
- Describe responsibilities, interfaces, architectural relationships, usage, verification and relevant limitations.
- Create additional documentation only when it serves a distinct purpose.
- Describe the current state only; update or remove superseded documentation in place. Do not maintain changelogs, dated progress entries, migration histories or implementation diaries in documentation. Use Git commits and pull requests for change history. Preserve required scientific evidence and operational audit records separately in their owning domains.
- Document non-obvious behavior, contracts, constraints and design rationale rather than restating implementation.
- Use verifiable references and preserve access to relevant historical records.
- Do not expose secrets, private resources or machine-specific paths.

Maintain clear ownership of information:

| Resource | Responsibility |
|---|---|
| AGENTS.md | Repository-wide engineering guidelines |
| README.md | Project or module documentation |
| Code documentation | Local behavior, contracts and constraints |
| Schemas and configuration | Machine-readable contracts and settings |
| Backlog | Requirements and planned work |
| Git and pull requests | Implementation and decision history |

Avoid duplicating information across documents. Reference its authoritative source instead.

## 3. Development & Verification

- Establish scope and acceptance criteria before implementation.
- Inspect existing architecture, contracts, documentation and tests before making changes.
- Prefer extending existing components over introducing unnecessary alternatives.
- Keep changes focused on the agreed scope.
- Do not perform unrelated refactoring or speculative architectural improvements.
- Preserve existing contracts and backward compatibility unless changes are explicitly within scope.
- Follow module-specific integrity, security and operational requirements.
- Colocate unit tests with their owning modules. For new or modified test layouts, keep a single test file beside its implementation; group two or more test files and their test-only fixtures in a local `tests/` directory.
- Place integration and cross-module tests at the appropriate common ownership level.
- Keep production code independent of tests and test infrastructure.
- Prefer deterministic and isolated tests.
- Group Python module declarations by kind: imports, constants, helper functions and validators, type aliases and type variables, then classes. Respect declaration dependencies and keep related declarations together.
- Use native pytest conventions for Python tests: plain test functions, assertions, fixtures and parametrization. Use test classes only when justified.
- Before writing or modifying code, read the current effective linting, formatting and editor configuration for the affected language and directory, including applicable nested configurations. Read the corresponding reference in [examples/code-style](examples/code-style/README.md) when available. Do not rely on memorized settings or tool defaults.
- Follow the configured naming, linting and formatting conventions. Treat tool configuration as authoritative for automated rules; examples illustrate their application.
- Use one blank line between distinct logical groups within a function, including validation, initialization, processing, loops and final result construction where appropriate. Keep closely related operations together; avoid arbitrary or excessive spacing.
- Avoid deep control-flow nesting. Prefer early returns, guard clauses and early continues to keep the normal path flat. Extract cohesive functions only when justified by their responsibility; do not fragment logic merely to satisfy metrics. Respect the configured nesting limit.
- Prefer compact single-line calls and collections when they fit the configured line width; let the formatter determine multiline layout. Preserve semantic blank lines between logical groups.
- For embedded SQL, use uppercase keywords, snake_case identifiers, four-space indentation, one column declaration per line and nested multiline layout for complex constraints. Keep simple queries on one line when they fit the configured width. Follow the language reference example.
- Place the opening and closing delimiters of multiline string literals on separate lines where safe. Never reflow byte-sensitive strings, serialized payloads, pinned inputs or other content whose exact representation is contractual. Review SQL whitespace changes for semantic equivalence.
- Run the applicable formatter and linter on changed code before review, without modifying protected or unrelated files.
- Run relevant tests and validation checks.
- Report actual results, limitations and unverified assumptions.
- Distinguish implemented functionality from planned architecture.

### Repository Workflow

- One technical ticket, one pull request into `dev`, one squash commit.
- Include the ticket identifier, scope and verification results in the pull request.
- Do not merge without owner approval.
- Mark a ticket complete only after its acceptance criteria are satisfied and the merge is confirmed.
- Reserve `main` for approved releases.

Apply these guidelines to new and modified components. Do not treat them as authorization for unrelated repository-wide migrations or refactoring.
