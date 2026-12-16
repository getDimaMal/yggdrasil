from uuid import UUID

from pydantic import UUID5, Field, model_validator

from ..data_contract_model import DataContractModel
from ..data_contract_utils import create_relationship_id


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
