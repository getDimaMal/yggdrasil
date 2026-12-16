from pydantic import UUID5

from ..contract_model import ContractModel, NonBlank


class Source(ContractModel):
    id: UUID5
    title: NonBlank
