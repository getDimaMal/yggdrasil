# Data contract

- `source/source_models.py` — sources, versions, rights and provenance.
- `academic/academic_models.py` — academic items and structural relationships.
- `SourceService` / `AcademicService` — deterministic IDs and graph validation.
- `DataContractModel` — strict, immutable Pydantic v2 models; no extra fields.
- `data_contract_utils.py` — shared UUID and graph helpers.

## Rules

- UUID v5: fixed project namespace, stable source keys, exact version labels and unambiguous occurrence keys.
- Relationship IDs include the contract kind and ordered endpoints.
- Preserve explicit source structure, original content and order; do not infer semantics.
- Unknown rights are explicit nulls, not permission.
- Reject duplicate IDs, missing endpoints and cycles.
- Store records as ordered JSON arrays.
- JSON uses camel-case endpoint aliases (`by_alias=True`).
- Producers validate output; consumers validate input without re-extraction.
- No I/O, source-specific parsing or research authorization. Historical and experiment contracts remain separate.

## Array formats

The caller supplies the schema and integer format version explicitly from the producer or consumer contract at the selected revision. The schema matches the [collection filename](../../../../data/README.md#source-collections) without `.json`. A standalone array carries no format metadata, even when a row contains a `version` field.

```python
from core.data_contract import validate_json_array

items = validate_json_array(raw, schema="academic-items", version=1)
```

- `data_contract_format.py` lists the supported pairs. All five schemas currently use version `1`. Unknown pairs and non-integer versions fail before parsing, including for empty arrays.
- `SourceVersion.version` preserves the exact release string (for example, `"v1.17.0"`). Never infer the array version from a release, a record shape or a directory name.
- Array validation checks individual records. Use `SourceService.validate` or `AcademicService.validate` for integrity across collections.
- Verify pinned bytes with the owning historical or experiment contract before any transformation. Never reserialize an array to verify an original file digest.
