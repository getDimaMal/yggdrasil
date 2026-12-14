# Code style examples

Representative examples of the current code style, adapted from the project's code. The authoritative settings are in the repository's tool configuration files. Keep the examples formatted, lint-clean and (for TSX) type-correct when those settings change. Add other languages when their tools are adopted.

Examples are not production code or executable test suites. Ordinary source checks exclude this directory. Application CI checks the web examples explicitly; inspect the relevant examples when changing style settings.

## Python

[python.py](python.py) illustrates the configured Ruff formatter and linting conventions. From the repository root, install the pinned development tools and check the example:

```sh
python -m pip install -r requirements-dev.txt
ruff check --no-force-exclude examples/code-style/python.py
ruff format --no-force-exclude --check examples/code-style/python.py
```

To update the reference after an approved configuration change:

```sh
ruff check --no-force-exclude --fix examples/code-style/python.py
ruff format --no-force-exclude examples/code-style/python.py
```

Review lint fixes before committing.

## TypeScript and SCSS

[typescript.tsx](typescript.tsx) and [StylesExample.module.scss](StylesExample.module.scss) illustrate the ESLint, Stylelint and Prettier conventions using representative Atlas code, including grouped runtime and type imports, models, algorithms, adapters, asynchronous loading, classes, React components and test patterns. From the repository root, install the pinned web tools and check the examples:

```sh
npm ci --prefix web
npm run typecheck:examples --prefix web
web/node_modules/.bin/eslint --config web/eslint.config.mjs --max-warnings 0 examples/code-style/typescript.tsx
web/node_modules/.bin/stylelint --config web/stylelint.config.mjs --max-warnings 0 examples/code-style/StylesExample.module.scss
web/node_modules/.bin/prettier --config web/.prettierrc.json --check examples/code-style/typescript.tsx examples/code-style/StylesExample.module.scss
npm run format:json:check --prefix web
```

The example has its own `tsconfig.json` extending the web configuration. `npm ci --prefix web` creates an ignored local link from `examples/code-style/node_modules` to `web/node_modules` (a junction on Windows), so the editor and TypeScript resolve the real dependencies and Vite SCSS declarations without a second installation. For existing installations or installs with lifecycle scripts disabled, run `npm run setup:examples --prefix web` once. The link helper never replaces an existing unrelated directory or link. Type checking emits no files and the example remains outside the application build and test discovery.

Use the same commands with `--fix` for the linters or `--write` instead of `--check` for Prettier when updating the examples. Review changes before committing.
