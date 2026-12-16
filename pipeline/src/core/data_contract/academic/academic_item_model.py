from enum import Enum

from pydantic import UUID5

from ..contract_model import ContractModel, NonBlank


class AcademicItemKind(str, Enum):
    GROUP = "group"
    TITLE = "title"
    CODE = "code"
    TOPIC = "topic"
    REQUIREMENT = "requirement"
    COMPETENCY = "competency"
    COURSE = "course"
    EXAMPLE = "example"
    NOTE = "note"


class AcademicItem(ContractModel):
    id: UUID5
    kind: AcademicItemKind
    content: NonBlank
