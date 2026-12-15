# Atlas frontend

## Architecture

`src/core`, `src/features`, and `src/pages` are sibling directories. Keep core independent of the knowledge domain. Application bootstrap and provider setup live in `main.tsx`; `App.tsx` composes pages.

- `features/knowledge-graph` owns the map contract, loading, validation, indexing, filtering, traversal, detail data preparation, and the controlled filter UI.
- `features/graph-view`, `features/table-view`, and `features/details-view` own presentation contracts and rendering. They do not import the knowledge-graph or one another. Graph layout uses neutral groups, bands and edge categories supplied by the page.
- `pages/atlas` owns loading, selected node, filters, and view state. It adapts the domain model to the presentation contracts and coordinates feature inputs and callbacks. The graph remains lazy-loaded.

Imports may stay within their owner or point to core; a page can import features and the application can import pages. Do not import sibling features, parent implementation or unrelated pages. Keep the module graph acyclic.

Use relative imports within a functional owner (for example, `./DetailsView.module.scss`) and the `@/` alias, rooted at `web/src/`, across owners (including shared SCSS resources such as `@/core/styles/surface`). The external demo graph asset is referenced directly from its repository location.

Each feature and page exposes its public API through a root `index.ts`. Import it as `@/features/details-view` or `@/pages/atlas`, without a trailing slash or deep import. Use explicit named value and type re-exports only; export only what consumers need. Internal files must not import their own public API. Do not create aggregate feature/page barrels or unnecessary indexes. Keep graph runtime imports lazy and graph contracts type-only in the page.

`npm run typecheck` runs ESLint, the architecture checker and TypeScript. ESLint owns script import syntax restrictions and public index syntax; the architecture checker verifies resolved relative and alias imports/exports, literal dynamic imports, type imports, SCSS dependencies, public API boundaries, and cycles among internal source files. Neither detects arbitrary computed import paths.

## File naming

Use kebab-case for functional module directories, camelCase for TypeScript implementation files and operations, and PascalCase for React component files and their colocated styles.

Use descriptive `name.role.ts` (or `name.role.tsx` when JSX is needed) filenames for files with a distinct architectural or technical responsibility, such as `knowledgeGraph.model.ts`, `graphView.types.ts`, `graph.adapter.ts`, `atlas.adapter.tsx`, `preferences.storage.ts`, or `graphLayout.config.ts`. Roles such as model, types, service, adapter, storage, config and controller must reflect actual responsibilities; do not introduce layers merely to use a suffix. Avoid anonymous `model.ts`, `types.ts`, `utils.ts`, and `helpers.ts` files. Named operations such as `filterGraph.ts` and `loadGraph.ts` need no role suffix. Use `useName.ts` for hooks, `Name.tsx` for components, `Name.module.scss` for their styles, and append `.test` before the extension of the corresponding implementation filename (for example, `graph.adapter.test.ts`). Use `Name.e2e.spec.ts` for browser E2E scenarios and `name.fixture.ts` for typed test fixtures. Keep public `index.ts` entry points as an intentional exception. Prefer informative names over globally unique filenames.

## Styles

Use colocated `ComponentName.module.scss` files for component and page styles. Apply BEM principles (independent components, explicit elements and state modifiers, composition, and low specificity) without mandatory BEM class-name syntax: CSS Modules provide local scope.

Use concise semantic camelCase class names within each module, such as `root` for a single root container, `header`, `content`, `relatedLink`, and state classes such as `selected`. Avoid repeating the owning component name in local classes. Keep selectors shallow and avoid coupling styles to external DOM structure. Compose local classes for modifiers where needed; do not add wrapper elements or redundant modifiers merely to follow a naming pattern.

Shared theme foundations and the surface mixin live in `core/styles`; use Sass `@use` for shared style resources. Only global foundations and necessary third-party integration are global. Preserve responsive behavior and do not use generated class names in E2E selectors.

## Editor setup

For VS Code, open the repository root and run `npm ci` in `web/`. The workspace recommends [Quick CSS Modules](https://marketplace.visualstudio.com/items?itemName=c75.quick-css-modules) for navigation from a class reference such as `styles.zoomControls` in `GraphView.tsx` to the corresponding SCSS selector. Install the recommended extension and use Cmd/Ctrl-click or F12. The extension is optional editor tooling; no npm language-service plugin or build dependency is required.

The workspace setting points to the installed TypeScript SDK at `web/node_modules/typescript/lib`. In a TSX file, select **TypeScript: Select TypeScript Version → Use Workspace Version** if needed. If an older VS Code release does not recognize `js/ts.tsdk.path`, set `typescript.tsdk` to the same path in local workspace settings.

The installation also links the code style examples to the existing web dependencies for editor diagnostics; see [code style examples](../examples/code-style/README.md).

## Code quality

Run `npm run lint` for ESLint (TS/JS/React, including tests and tooling) and Stylelint (SCSS/CSS); use `npm run lint:code` or `npm run lint:styles` separately. Use `npm run lint:fix` for supported fixes, `npm run format` to apply Prettier, and `npm run format:check` for a read-only check. Review automatic changes before committing. Tool versions are pinned in `package.json` and `package-lock.json`. Generated outputs, dependencies and the lockfile are excluded from formatting; scientific inputs are outside the web scope. JSON formatting delegates to the explicit repository allowlist; see the [root JSON and editor configuration](../README.md#json-and-editor-configuration).

ESLint uses recommended JS, TypeScript, React and Hooks rules, limits nested control-flow blocks to four and sorts imports into Node built-ins, external packages (React and React DOM first, Vite and @vitejs packages next, then other packages alphabetically), aliases, side-effect imports, relative modules, type-only imports and style bindings. Type-only imports use separate declarations and follow the same framework priorities within their own group. Side-effect imports retain their relative order. Standalone single-line `if` guards containing only `return`, `continue`, `break` or `throw` may omit braces; all other branches and loop bodies require braces. The local ESLint rule checks this exception without requiring removal of existing braces. Formatting conflicts are disabled. Stylelint uses the recommended SCSS rules and enforces camelCase local CSS Module classes, with CSS Modules syntax exceptions. Prettier owns formatting for code and styles (four-space indentation, double quotes, LF line endings, 100-column print width and compact objects where they fit; two spaces for JSON configuration). Workspace extensions provide editor diagnostics and formatting; saves do not automatically rewrite files.

ESLint's built-in `no-restricted-syntax` checks literal absolute imports, production imports of test libraries, and explicit named local re-exports in public indexes. Source files cannot disable these rules inline. The architecture checker retains module discovery, dependency resolution, owner/import boundaries, production-to-test file restrictions, cycle detection (including type dependencies) and SCSS import restrictions. This avoids duplicate script checks without adding architecture plugins. `npm run typecheck` invokes code lint before graph and type checks, preserving the build gate. See [code style examples](../examples/code-style/README.md).

## Testing

Run `npm test` from `web/` for the deterministic Vitest unit and integration suite, or `npm run test:watch` during development. Vitest reuses Vite's aliases and React transform in two projects: `*.test.ts` and `*.test.js` run in Node, while `*.test.tsx` and `*.test.jsx` run in jsdom. Use a file-level `@vitest-environment` directive only for exceptions. Component tests use React Testing Library; the jsdom project registers cleanup after each test in `vitest.setup.ts`. Import test APIs from Vitest rather than relying on globals.

Colocate tests with their functional owner. Keep a single test file beside its implementation; when a directory contains two or more test files, group them and their test-only fixtures and mocks in a local `tests/` subdirectory. Retain the `.test.ts`, `.test.tsx`, `.fixture.ts` and corresponding mock suffixes. Use the same test suffixes for unit and integration tests; place cross-module integration tests at the common owner. Name each `describe` after the exact function, class, method, component or hook under test (for example, `filterGraph` or `GraphModel.update`); use `it` to describe the behavior. Nested suites may group methods under their class. Do not expose test-only files through public APIs or import them or test libraries from production code. Stub network requests and restore mocks after each test. Browser-specific canvas, layout and interaction behavior remains covered by Playwright in `e2e/`; Vitest discovers application tests within `src/` and Node tooling contract tests within `scripts/`. Run `npm run test:coverage` for V8 line, branch, function and statement coverage, including unimported source files. See the [repository coverage commands and baseline gates](../README.md#test-coverage) for the reporting command, exclusions and CI artifacts.

## Verification

From `web/`, run `npm ci`, `npm run lint`, `npm run format:check`, `npm test`, `npm run typecheck`, `npm run build`, and `npm run test:e2e` with the installed Playwright browser. Browser E2E scenarios (`*.e2e.spec.ts`) and their fixtures live in `e2e/`, separate from production code. Colocate unit tests with their owning modules; do not import test-only files into production code. See the [root README](../README.md) for the map contract, offline verification and Pages artifact checks.
