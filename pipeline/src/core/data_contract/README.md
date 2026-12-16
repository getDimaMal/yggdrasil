# Data contract

- `source/source_models.py` — sources, versions, rights and provenance.
- `academic/academic_models.py` — academic items and structural relationships.
- `SourceService` / `AcademicService` — deterministic IDs and cross-collection integrity.
- `DataContractModel` — strict, immutable Pydantic v2 models with no extra fields.
- `data_contract_utils.py` — shared UUID and graph helpers.

## Rules

- Use UUID v5 with the fixed namespace, stable source and occurrence keys, exact release labels and ordered relationship endpoints.
- Preserve explicit structure, content and order without semantic inference. Unknown rights are explicit nulls.
- Reject duplicate IDs, missing endpoints and cycles.
- Use camel-case JSON aliases (`by_alias=True`).
- Producers validate output; consumers validate input. No I/O, source-specific parsing or research authorization.

## Format versioning

- JSON collections are ordered arrays. Callers supply the schema (filename without `.json`) and integer version explicitly. Arrays carry no format metadata.
- All five schemas currently support version 1. Reject unknown schema/version pairs.
- Release labels are independent of format versions.
- Preserve historical formats and verify pinned bytes before transformation.

```python
from core.data_contract import validate_json_array

items = validate_json_array(raw, schema="academic-items", version=1)
```
