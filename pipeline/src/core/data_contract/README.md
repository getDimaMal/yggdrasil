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
- Store records as ordered JSON arrays. Validate with `TypeAdapter(list[AcademicItem]).validate_json(raw, strict=True)` or the corresponding record type.
- JSON uses camel-case endpoint aliases (`by_alias=True`).
- Producers validate output; consumers validate input without re-extraction.
- No I/O, source-specific parsing or research authorization. Historical and experiment contracts remain separate.
