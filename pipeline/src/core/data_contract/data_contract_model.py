from typing import Annotated, Generic, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("empty_content")
    return value


NonBlank = Annotated[str, AfterValidator(_nonblank)]


class DataContractModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


Record = TypeVar("Record", bound=DataContractModel)


class DataContractCollection(DataContractModel, Generic[Record]):
    version: int = Field(ge=1, le=1)
    records: list[Record]
