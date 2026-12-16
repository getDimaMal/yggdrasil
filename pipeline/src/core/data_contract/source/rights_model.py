from ..data_contract_model import DataContractModel, NonBlank


class Rights(DataContractModel):
    license: NonBlank | None
    attribution: NonBlank | None
    restrictions: NonBlank | None
    reference: NonBlank | None
