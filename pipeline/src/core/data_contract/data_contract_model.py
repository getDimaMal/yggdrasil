from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("empty_content")
    return value


NonBlank = Annotated[str, AfterValidator(_nonblank)]


class DataContractModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
