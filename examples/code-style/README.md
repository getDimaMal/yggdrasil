# Code style examples

Representative examples of the current code style, adapted from the project's code. The authoritative settings are in the repository's tool configuration files. Keep the examples formatted and lint-clean when those settings change. Add other languages when their tools are adopted.

Examples are not production code or executable test suites. Ordinary automated checks exclude this directory; inspect it explicitly when changing style settings.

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
