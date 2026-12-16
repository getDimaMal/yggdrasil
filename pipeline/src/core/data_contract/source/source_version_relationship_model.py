from pydantic import UUID5, Field, model_validator

from ..contract_model import ContractModel
from ..identity import source_version_relationship_id


class SourceVersionRelationship(ContractModel):
    id: UUID5
    source_id: UUID5 = Field(alias="sourceId")
    target_id: UUID5 = Field(alias="targetId")

    @model_validator(mode="after")
    def validate_identity(self):
        if self.source_id == self.target_id:
            raise ValueError("self_relationship")
        if self.id != source_version_relationship_id(self.source_id, self.target_id):
            raise ValueError("invalid_relationship_id")
        return self
