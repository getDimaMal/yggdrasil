# Data contract

Shared domain contracts independent of functional features, storage and transport.
The `source/` and `academic/` modules own their respective models and tests.
`SourceService` and `AcademicService` expose identity creation and collection validation.
Models enforce record-local invariants; `data_contract_utils.py` supplies shared UUID and graph helpers.
Pydantic v2 validates source identities, editions/releases, embedded rights,
provenance edges, academic occurrences and explicit structural links. JSON uses
camel-case relationship endpoints; serialize with `by_alias=True`. Source
version labels are not schema versions.

Use UUID v5 with the fixed project namespace. Source keys and occurrence keys
are stable producer inputs, not inferred academic identities. A source version
ID derives from its source ID and exact version label. Academic occurrences
derive from the relevant source version and an unambiguous occurrence key.
Relationship IDs include model name and ordered endpoints. Preserve original
content and ordering; unknown rights are represented by explicit null fields,
never permission.

Producers validate complete collections before publication; consumers validate
their input contracts without duplicating extraction. The graph checks reject
duplicate IDs, missing endpoints and cycles. The models do not perform I/O,
semantic analysis, source-specific parsing or research authorization.

Existing experiment and historical wire formats remain separate.
