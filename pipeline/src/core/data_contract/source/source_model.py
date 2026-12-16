from pydantic import UUID5

from ..data_contract_model import DataContractModel, NonBlank


class Source(DataContractModel):
    id: UUID5
    title: NonBlank
