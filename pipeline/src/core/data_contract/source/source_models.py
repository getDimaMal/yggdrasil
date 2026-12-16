from typing import Literal
from uuid import UUID

from pydantic import UUID5, Field, model_validator

from ..data_contract_model import DataContractCollection, DataContractModel, NonBlank
from ..data_contract_utils import create_id, create_relationship_id


class Source(DataContractModel):
    id: UUID5
    title: NonBlank


class Rights(DataContractModel):
    license: NonBlank | None
    attribution: NonBlank | None
    restrictions: NonBlank | None
    reference: NonBlank | None


class SourceVersion(DataContractModel):
    id: UUID5
    source_id: UUID5 = Field(alias="sourceId")
    version: NonBlank
    rights: Rights

    @staticmethod
    def create_id(source_id: UUID, version: str) -> UUID:
        return create_id(source_id, version, error="empty_version")

    @model_validator(mode="after")
    def validate_identity(self):
        if self.id != self.create_id(self.source_id, self.version):
            raise ValueError("invalid_source_version_id")
        return self


class SourceVersionRelationship(DataContractModel):
    id: UUID5
    source_id: UUID5 = Field(alias="sourceId")
    target_id: UUID5 = Field(alias="targetId")

    @staticmethod
    def create_id(source_id: UUID, target_id: UUID) -> UUID:
        return create_relationship_id("source-version-relationship", source_id, target_id)

    @model_validator(mode="after")
    def validate_identity(self):
        if self.source_id == self.target_id:
            raise ValueError("self_relationship")
        if self.id != self.create_id(self.source_id, self.target_id):
            raise ValueError("invalid_relationship_id")
        return self


class SourceCollection(DataContractCollection[Source]):
    schema_name: Literal["source"] = Field(alias="schema")


class SourceVersionCollection(DataContractCollection[SourceVersion]):
    schema_name: Literal["source-version"] = Field(alias="schema")


class SourceVersionRelationshipCollection(DataContractCollection[SourceVersionRelationship]):
    schema_name: Literal["source-version-relationship"] = Field(alias="schema")
