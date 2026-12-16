from pydantic import UUID5, Field, model_validator

from ..contract_model import ContractModel, NonBlank
from ..identity import source_version_id
from .rights_model import Rights


class SourceVersion(ContractModel):
    id: UUID5
    source_id: UUID5 = Field(alias="sourceId")
    version: NonBlank
    rights: Rights

    @model_validator(mode="after")
    def validate_identity(self):
        if self.id != source_version_id(self.source_id, self.version):
            raise ValueError("invalid_source_version_id")
        return self
