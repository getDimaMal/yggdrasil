# Atlas frontend

## Architecture

`src/core`, `src/features`, and `src/pages` are sibling directories. Keep core independent of the knowledge domain. Application bootstrap and provider setup live in `main.tsx`; `App.tsx` composes pages.

- `features/knowledge-graph` owns the map contract, loading, validation, indexing, filtering, traversal, detail data preparation, and the controlled filter UI.
- `features/graph-view`, `features/table-view`, and `features/node-details` own presentation contracts and rendering. They do not import the knowledge-graph or one another. Graph layout uses neutral groups, bands and edge categories supplied by the page.
- `pages/atlas` owns loading, selected node, filters, and view state. It adapts the domain model to the presentation contracts and coordinates feature inputs and callbacks. The graph remains lazy-loaded.

Imports may stay within their owner or point to core; a page can import features and the application can import pages. Do not import sibling features, parent implementation or unrelated pages. Keep the module graph acyclic. Use relative imports for internal modules; the architecture check included in `npm run typecheck` verifies static relative import/export, literal dynamic import, type import and SCSS import boundaries and detects cycles among resolved internal source files. It does not replace review of runtime dependencies or detect arbitrary computed import paths.

## Styles

Use colocated `ComponentName.module.scss` files for component and page styles. Shared theme foundations and the surface mixin live in `core/styles`; use Sass `@use` for shared style resources. Only global foundations and necessary third-party integration are global. Preserve responsive behavior and keep nested selectors shallow. Do not use generated class names in E2E selectors.

## Verification

From `web/`, run `npm ci`, `npm run typecheck`, `npm run build`, and `npm run test:e2e` with the installed Playwright browser. Browser integration scenarios remain in `tests/`. See the [root README](../README.md) for the map contract, offline verification and Pages artifact checks.
