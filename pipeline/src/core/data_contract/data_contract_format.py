"""Resolve explicit format metadata for plain JSON arrays."""

from pydantic import TypeAdapter

from .academic import AcademicItem, AcademicRelationship
from .data_contract_model import DataContractModel
from .source import Source, SourceVersion, SourceVersionRelationship

_FORMATS = {
    ("sources", 1): TypeAdapter(list[Source]),
    ("source-versions", 1): TypeAdapter(list[SourceVersion]),
    ("source-version-relationships", 1): TypeAdapter(list[SourceVersionRelationship]),
    ("academic-items", 1): TypeAdapter(list[AcademicItem]),
    ("academic-relationships", 1): TypeAdapter(list[AcademicRelationship]),
}


def validate_json_array(raw: str | bytes, *, schema: str, version: int) -> list[DataContractModel]:
    # True and 1.0 compare equal to 1 in dictionary keys.
    if type(schema) is not str or type(version) is not int or version <= 0:
        raise ValueError("invalid_data_format")

    adapter = _FORMATS.get((schema, version))
    if adapter is None:
        raise ValueError("unsupported_data_format")

    return adapter.validate_json(raw, strict=True)
