# Knowledge Pipeline v0.1

Code in `src/`, tests in `tests/`, scientific data in the repository's
`data/` directory. Python 3.12 standard library only. The current release
does not require Git history, a provider key, previous workflow artifacts,
or additional packages. Historical identifiers are informational.

From repository root:
```sh
export PYTHONPATH="$PWD/pipeline/src"
python -m unittest discover -s pipeline/tests -p 'test_*.py' -v
python pipeline/src/validate_manifest.py
python pipeline/src/validate_data.py
python pipeline/tests/test_scientific_review.py
```

Rebuild from pinned external source exports:
```sh
out="$(mktemp -d)"
python pipeline/src/sources.py --output "$out/frameworks"
python pipeline/src/matching.py --case "$out/frameworks/framework_nodes.json" --output "$out/matching"
python pipeline/src/review.py --case "$out/frameworks/framework_nodes.json" --edges "$out/frameworks/hierarchy_edges.json" --matching "$out/matching" --output "$out/review"
python pipeline/src/validate_manifest.py --generated-root "$out"
```

The working algorithms currently support only the frozen WA/VA mathematics
sample. Generic names indicate responsibilities, not support for arbitrary
countries. The source adapter will evolve as new datasets are admitted.
The manifest binds six current modules and all seven datasets by hashes.
The original evidence bytes are unchanged; historical embedded paths resolve
through the manifest's original_path mapping. The static Groq protocol is
retained as data, without an execution client. No new inference or canonical
graph modifications. Full raw exports are not locally archived, so rebuilding
depends on supplier availability.
