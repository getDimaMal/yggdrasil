# Code style examples

Representative, deliberately unformatted source and negative lint probes for evaluating tool configuration. Examples are not production code, runtime fixtures or executable tests. Never import or execute them. Preserve intentional violations and do not apply automated fixes to the reference files.

The authoritative configuration lives in the repository's tool configuration files. Examples illustrate the selected rules and candidates; they do not define policy. Update probes when rules change, and check that each selected lint rule has a representative negative case. Add other languages when their tools are adopted.

## Python

[python.py](python.py) contains adapted project constructs and synthetic negative probes. Ruff excludes this directory from ordinary linting and formatting, including explicitly passed paths, unless the exclusion is deliberately overridden. Pytest uses the repository's normal test paths and filename pattern.

From the repository root, with Ruff installed, inspect the current configuration without modifying the example:

```sh
ruff check --no-force-exclude examples/code-style/python.py
ruff format --no-force-exclude --diff examples/code-style/python.py
```

A nonzero lint or format-check exit status is expected for this example. Do not use `--fix` or in-place formatting on the reference file. For side-by-side previews with candidate widths:

```sh
for width in 88 100 120; do
    ruff format --line-length "$width" - < examples/code-style/python.py > "/tmp/yggdrasil-style-$width.py"
done
```

For isolated evaluation of candidate rules (not project policy):

```sh
ruff check --isolated --target-version py310 --select E401,E402,E711,E712,E713,E714,E722,E731,E741,F401,F811,F821,F841,I001 examples/code-style/python.py
ruff check --isolated --target-version py310 --select B006,B007,B008,B904,UP006,UP007,SIM101,SIM103,SIM108,C400,E501 examples/code-style/python.py
```

Keep candidate outputs outside the repository. Review unsafe lint fixes separately from formatting.
