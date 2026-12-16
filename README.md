# Yggdrasil

Yggdrasil aims to build open, evidence-based infrastructure for scientific and engineering knowledge: a versioned map of existing knowledge, justified prerequisites, source references and reviewed materials.

## Purpose

The canonical knowledge map is independent of any learner, teacher, educational client or AI provider. Individual learning paths, assessment records, retention and teaching belong to separate consuming systems.

Core principles:

- Traceability through stable identifiers, source versions, precise references and documented limitations.
- Extensibility across disciplines through shared foundations and justified dependencies; prerequisite relationships remain distinct from other semantic relationships.
- Reproducible, source-grounded research and review; provisional model outputs do not automatically become canonical knowledge.
- Independent, offline-first access to lawfully distributable resources, with explicit gaps where sources cannot be distributed.

These principles describe the intended direction, not a claim that the complete knowledge map or its supporting systems have already been implemented.

## Components

| Component | Responsibility |
| --- | --- |
| Atlas | Interactive graph and table for exploring a knowledge map. |
| [Knowledge Pipeline](pipeline/README.md) | Source acquisition, candidate retrieval and research data preparation. |
| [Auditor](pipeline/src/features/auditor/README.md) | Scientific review, bounded execution and evidence verification within the pipeline. |
| [Data](data/README.md) | Source metadata, versions, research evidence and checksums. |

The Atlas currently consumes synthetic demonstration data. The pipeline and auditor operate separately; integration of research results into the canonical graph is not implemented. Live experiments require separate owner authorization.

## Python environment

The supported runtime is Python 3.15. The exact CPython release is pinned in [`.python-version`](.python-version) and used by every Python GitHub Actions job. Install that release, then create a fresh virtual environment at the repository root:

```bash
python3.15 -m venv .venv
source .venv/bin/activate
python --version
python -m pip install -r requirements-dev.txt
```

On Windows, use `py -3.15 -m venv .venv` and activate with `.venv\Scripts\Activate.ps1` in PowerShell. Verify `python --version` matches `.python-version`. If an existing `.venv` uses another version, recreate it. In VS Code, install the recommended Python extension and select the workspace `.venv` via **Python: Select Interpreter** if an interpreter was previously selected. The workspace defaults to `.venv`.

## Atlas

The prototype displays 125 synthetic nodes across mathematics, physics, chemistry, computer science and engineering. Its map contract is provisional; demonstration content and external codes are not academic evidence.

### Local Development

Requirements: the [Python environment](#python-environment), Node.js 20.19+ (20.x) or 22.12+, and npm.

From the repository root:

```bash
python scripts/build_graph.py --input map/mock_academic_map.csv --output knowledge/graph.json
cd web
npm ci
npm run dev
```

Open the URL printed by Vite.

The graph groups knowledge domains into columns and academic levels into horizontal bands. Drag the background to pan; use the zoom controls or fit-to-selection control to navigate. Selecting a node highlights its ancestors, descendants and direct prerequisites in the current selection. Clicking the background clears the selection.

The table supports column sorting. Search by name or ID and filters apply to both views. The selected node's details persist when switching views and show relationships across the full map.

### Verification and Build

From the repository root:

```bash
python -m pytest tests scripts/tests
python scripts/build_graph.py --input map/mock_academic_map.csv --output knowledge/graph.json
cd web
npm ci
npm run typecheck
npm run build
npm run preview
```

Run all Python tests from the repository root with `python -m pytest` in the activated environment. The Pipeline suite also requires Git with SHA-256 support. Run `python -m pytest --collect-only -q` to inspect discovery. The shared configuration in `pyproject.toml` discovers colocated native pytest tests. Prefer plain test functions, assertions, `pytest.raises`, named fixtures and parametrization; use native subtests for generated cases and classes only for justified shared context. `unittest.mock` remains supported.

Regenerate the JSON after changing the input CSV. Vite consumes `knowledge/graph.json` directly and includes it as a static asset in `web/dist/`. The generated file is also available to agents in `knowledge/`.

From `web/`, install Chromium and run the browser tests:

```bash
npx playwright install chromium
npm run test:e2e
```

With Google Chrome installed, use `PLAYWRIGHT_BROWSER_CHANNEL=chrome npm run test:e2e`.

The browser tests use a separate fixture and verify the graph, table, view switching, search and empty selections. The test command builds the application; Playwright starts a local preview server.

The [Application CI workflow](.github/workflows/ci.yml) runs on pull requests into `dev`: Python lint and formatting checks, tests and byte-for-byte demo graph verification, TypeScript checks, production build, Pages artifact validation and Playwright tests.

See the [Atlas frontend README](web/README.md) for module ownership, dependency boundaries and SCSS Modules.

### JSON and editor configuration

From the repository root, run `python scripts/check_json.py` for strict UTF-8 JSON syntax and duplicate-key validation (including nested objects and non-standard numeric constants). It reads root JSON, maintained configuration under `.vscode/`, `web/` and `examples/code-style/`, plus the committed demo graph and auditor protocol. Dependencies, generated local outputs, historical research datasets and execution/wire artifacts are excluded from discovery; their owning semantic and integrity validators remain authoritative.

After `npm ci --prefix web`, use `npm run format:json:check --prefix web` for the read-only Prettier check or `npm run format:json --prefix web` to format explicitly allowed configuration. Only the six named editable configuration files in the root `.prettierignore` may be formatted; the lockfile, generated graph, data manifests, protocol, raw/source data, wire payloads, and byte-pinned research and execution evidence must not be reformatted. New editable JSON requires an explicit allowlist update; never add a pinned file. Do not use a repository-wide formatter or editor Force Format on protected artifacts.

The root `.editorconfig` defines indentation and line endings for maintained code and editable JSON. VS Code uses Ruff for Python and the installed web Prettier for JavaScript, TypeScript, CSS, SCSS and editable JSON. Install the recommended extensions; keep automatic format-on-save disabled for JSON/JSONC. Use the pinned CLI tools as the authoritative checks. Both existing CI verification workflows check syntax without writes; Application CI also checks editable JSON formatting. Existing scientific, graph, manifest and request integrity checks remain in place.

### Map Contract

The input is UTF-8 CSV with comma delimiters and standard double-quote escaping. Column order is arbitrary. The header includes:

| Field | Meaning |
| --- | --- |
| `id` | Non-empty, stable, unique ID without semicolons. Synthetic nodes use the `MOCK-` prefix. |
| `parent_id` | Parent ID; empty for root nodes. |
| `name` | Non-empty node name. |
| `level` | `Foundation`, `Bachelor`, `Master` or empty. |
| `type` | `domain`, `discipline` or `topic`. |
| `domain` | Non-empty knowledge domain. |
| `prerequisite_ids` | Semicolon-separated prerequisite IDs; empty if none. |
| `external_codes` | Optional semicolon-separated external codes. Demo codes use the `DEMO-` prefix. |
| `description` | Short description; may be empty. |

JSON version 1 contains `metadata`, `nodes` and `edges`. A `contains` edge points from parent to child; a `prerequisite` edge points from prerequisite to dependent. Additional CSV columns are retained as strings in `node.attributes`. The interface uses the core contract fields.

The converter preserves row and list order. It rejects duplicate IDs and edges, missing endpoints, self-references and cycles within either relationship type. On failure it returns a non-zero exit code and leaves the previous JSON intact.

### Future Academic Data Integration

Once a reviewed export is available using the CSV contract, pass it to the converter in audit mode. For example, with a future `map/academic_map.csv`:

```bash
python scripts/build_graph.py --input map/academic_map.csv --output knowledge/graph.json --mode audit
```

The default `mock` mode displays the Demo / Mock data label; `audit` removes it. Rebuild the application after replacing the data. A different export schema would require a compatible converter adaptation. The mode itself does not establish academic validity or approval.

### Limitations

- The full map initially opens at overview scale; on narrow screens, zoom in or switch to the table to read labels.
- The layout groups nodes by domain and hierarchy; prerequisite edges may cross in dense views.
- A server, authentication, database and map editor are outside the current MVP.

The interface uses React 18 and Gravity UI: [UIKit 8](https://gravity-ui.com/libraries/uikit), [Graph 1.13](https://gravity-ui.com/libraries/graph) and [Table 2](https://gravity-ui.com/libraries/table).

### GitHub Pages

The [Atlas demo publishing workflow](.github/workflows/pages.yml) regenerates the demo graph and publishes `web/dist/` on updates to `dev`. This is a demonstration environment, not a canonical knowledge release.

For initial setup, select **Settings → Pages → Build and deployment → Source → GitHub Actions**. If the first run occurred before Pages was enabled, dispatch the workflow manually for `dev`. The deployment reports the site URL.

The artifact is checked before upload: it contains `index.html`, built JavaScript, CSS, fonts and a single demonstration graph JSON. Run the same check locally from the repository root after building with demo data:

```bash
python scripts/check_pages_artifact.py
```

## Knowledge Pipeline

The pipeline supports preparation of research inputs, provisional scientific review and bounded experiment execution. The auditor compares requirements using multiple models; neither candidates nor review decisions automatically change canonical knowledge.

See the [Pipeline README](pipeline/README.md) for components, offline verification, network reconstruction and task preparation, and the [Auditor README](pipeline/src/features/auditor/README.md) for architecture, contracts, execution safety and testing.

## Development and Releases

### Python code quality

With the [Python environment](#python-environment) active, run from the repository root:

```sh
ruff check .
ruff format --check .
```

To format maintained Python code, run `ruff format .`. For reviewed lint fixes, run `ruff check --fix --no-unsafe-fixes .` and inspect the diff before committing. `pyproject.toml` is the authoritative configuration. The [code style examples](examples/code-style/README.md) are checked explicitly and excluded from normal discovery, along with data, generated knowledge and test fixture directories. Preserve byte-sensitive inputs and review affected code pins before changing maintained code. CI checks without rewriting files.

Follow [AGENTS.md](AGENTS.md) for repository-wide engineering principles and the ticket, pull request and verification workflow. Read the relevant component documentation before changing its implementation.

The permanent `dev` branch is the integration branch; `main` is reserved for approved releases. A release pull request from `dev` into `main` is a separate step. A regular merge preserving integration squash commits is preferred for releases, subject to owner agreement. New GitHub Issues are not required for internal backlog tickets; existing issue links remain historical records.

### Test coverage

Install the pinned Python and web dependencies as above. From the repository root, run the same coverage commands as offline CI:

```bash
python -m coverage run --source=scripts -m pytest tests scripts/tests -v
python -m coverage report -m
mkdir -p coverage/python-scripts
python -m coverage json -o coverage/python-scripts/coverage.json
python -m coverage html -d coverage/python-scripts/html
python scripts/report_coverage.py scripts coverage/python-scripts/coverage.json

python -m coverage run --source=pipeline/src -m pytest pipeline -v
python -m coverage report -m
mkdir -p coverage/python-pipeline
python -m coverage json -o coverage/python-pipeline/coverage.json
python -m coverage html -d coverage/python-pipeline/html
python scripts/report_coverage.py pipeline coverage/python-pipeline/coverage.json

npm run test:coverage --prefix web
python scripts/report_coverage.py web web/coverage/coverage-summary.json
```

The Python runs measure separately `scripts/` and `pipeline/src/`, including unimported Python files and namespace packages; tests and fixtures within test directories are excluded. Web V8 coverage measures `web/src/` and `web/scripts/`, including unimported source files; test directories, test/spec/fixture/mock suffixes and declaration-only `.d.ts` files are excluded. Build and test configuration, style-only assets, external dependencies, generated output, examples and research data are outside executable production coverage. The reporter verifies the exact eligible source inventory and aggregates covered/total counts rather than averaging file percentages. Empty metrics display as not applicable.

These are in-process offline unit/integration measurements: child-process CLI execution and browser Playwright coverage are not collected. Tests of those paths still run; the code remains in the denominator. Both Python suites use the runtime pinned in `.python-version` in local development and CI. Do not mix Python and web metrics or count live experiments.

Regression gates are defined in [scripts/report_coverage.py](scripts/report_coverage.py), rounded down to hundredths of a percentage point from measured baselines. A failing metric exits nonzero; lowering a minimum or changing scope requires owner review. No automatic threshold updates.

| Scope | Lines | Branches | Functions | Statements |
| --- | ---: | ---: | ---: | ---: |
| Python tooling | 82.60% | 78.66% | — | — |
| Python Pipeline | 96.78% | 89.07% | — | — |
| Web (combined) | 43.56% | 39.89% | 41.52% | 43.50% |
| TypeScript | 57.95% | 55.37% | 46.39% | 57.92% |
| JavaScript | 9.91% | 9.67% | 19.04% | 9.23% |

Existing CI job summaries report language and module rates; the generated HTML/JSON artifacts show per-file coverage and uncovered lines. Reports and local coverage data are ignored by Git. No external coverage service or live inference is required.

## GitHub Actions

| Workflow | Responsibility |
| --- | --- |
| [CI · Application](.github/workflows/ci.yml) | Atlas and converter verification on pull requests into dev |
| [CI · Knowledge Pipeline](.github/workflows/knowledge-pipeline.yml) | Offline snapshot verification; explicit manual reconstruction mode |
| [Publish · Atlas demo](.github/workflows/pages.yml) | Build and deploy the demonstration site from dev |
| [Auditor experiment execution](.github/workflows/auditor-execution.yml) | Separately authorized execution on a protected experiment ref |

The application CI and Pages publisher share the [Atlas build action](.github/actions/build-atlas/action.yml); publication permissions remain confined to the separate deployment job. Keep workflow files functional rather than experiment-specific. Orchestration calls existing commands; application logic belongs to its owning component. Review triggers, permissions, required checks and protected Environment bindings before replacing a workflow. Preserve unique scientific evidence in its owning inventory before retiring any scenario. See [Auditor execution safety](pipeline/src/features/auditor/README.md#execution-safety).
