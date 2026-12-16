from uuid import UUID

from pydantic import UUID5, Field, model_validator

from ..data_contract_model import DataContractModel, NonBlank
from ..data_contract_utils import create_id
from .rights_model import Rights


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
