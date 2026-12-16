from ..contract_model import ContractModel, NonBlank


class Rights(ContractModel):
    license: NonBlank | None
    attribution: NonBlank | None
    restrictions: NonBlank | None
    reference: NonBlank | None
