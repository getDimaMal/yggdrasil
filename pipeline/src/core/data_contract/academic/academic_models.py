from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import UUID5, Field, model_validator

from ..data_contract_model import DataContractCollection, DataContractModel, NonBlank
from ..data_contract_utils import create_relationship_id


class AcademicItemKind(str, Enum):
    # Classify explicit source structure; do not infer academic meaning.
    # fmt: off
    GROUP = "group"              # Explicit structural container of other items.
    TITLE = "title"              # Separately represented heading or title.
    CODE = "code"                # Separately represented original source identifier.
    TOPIC = "topic"              # Explicitly named subject or content topic.
    REQUIREMENT = "requirement"  # Explicit prescribed learning or assessment outcome.
    COMPETENCY = "competency"    # Explicitly identified competency or capability.
    COURSE = "course"            # Explicitly identified course or programme of study.
    EXAMPLE = "example"          # Source-provided illustrative example or worked example.
    NOTE = "note"                # Explicit explanatory note, annotation or footnote.
    # fmt: on


class AcademicItem(DataContractModel):
    id: UUID5
    kind: AcademicItemKind
    content: NonBlank


class AcademicRelationship(DataContractModel):
    id: UUID5
    source_id: UUID5 = Field(alias="sourceId")
    target_id: UUID5 = Field(alias="targetId")

    @staticmethod
    def create_id(source_id: UUID, target_id: UUID) -> UUID:
        return create_relationship_id("academic-relationship", source_id, target_id)

    @model_validator(mode="after")
    def validate_identity(self):
        if self.source_id == self.target_id:
            raise ValueError("self_relationship")
        if self.id != self.create_id(self.source_id, self.target_id):
            raise ValueError("invalid_relationship_id")
        return self


class AcademicItemCollection(DataContractCollection[AcademicItem]):
    schema_name: Literal["academic-item"] = Field(alias="schema")


class AcademicRelationshipCollection(DataContractCollection[AcademicRelationship]):
    schema_name: Literal["academic-relationship"] = Field(alias="schema")
