# Data contract

- `source/source_models.py` — self-contained source versions, file descriptors, rights and provenance.
- `academic/academic_models.py` — academic items and structural relationships.
- `SourceContract` / `AcademicContract` — deterministic IDs and cross-collection integrity.
- `DataContractModel` — strict, immutable Pydantic v2 models with no extra fields.
- `data_contract_utils.py` — shared UUID and graph helpers.

## Rules

- Use UUID v5 with the fixed namespace, stable source and occurrence keys, exact release labels and ordered relationship endpoints.
- A `SourceVersion` owns `sourceKey`, `title`, `version`, `rights` and ordered `files` (`path` relative to `raw/`, exact HTTPS `url`, lowercase raw-byte `sha256`). Empty files collections are valid metadata; they do not establish availability or rights. No standalone source record.
- Derive the version ID as `uuid5(uuid5(PROJECT_NAMESPACE, source_key), version)`; the intermediate UUID is an internal identity namespace, not a stored entity or public ID operation. Use `SourceContract.create_version_id(source_key, version)`.
- Preserve explicit structure, content and order without semantic inference. Unknown rights are explicit nulls.
- Reject duplicate IDs, missing endpoints and cycles.
- Use camel-case JSON aliases (`by_alias=True`).
- Producers validate output; consumers validate input. No I/O, source-specific parsing or research authorization.

## Format versioning

- JSON collections are ordered arrays. Callers supply the schema (filename without `.json`) and integer version explicitly. Arrays carry no format metadata.
- `source-versions` supports version 2. `source-version-relationships`, `academic-items` and `academic-relationships` support version 1. Reject unknown schema/version pairs, including the retired separate source array and source-version format 1.
- Release labels are independent of format versions.
- Preserve historical formats and verify pinned bytes before transformation.

```python
from core.data_contract import validate_json_array

items = validate_json_array(raw, schema="academic-items", version=1)
```
