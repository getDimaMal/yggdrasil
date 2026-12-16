from .academic import AcademicItem, AcademicItemKind, AcademicRelationship, AcademicService
from .data_contract_format import validate_json_array
from .source import Rights, Source, SourceService, SourceVersion, SourceVersionRelationship

__all__ = [
    "AcademicItem",
    "AcademicItemKind",
    "AcademicRelationship",
    "AcademicService",
    "Rights",
    "Source",
    "SourceService",
    "SourceVersion",
    "SourceVersionRelationship",
    "validate_json_array",
]
