from enum import Enum

from pydantic import UUID5

from ..data_contract_model import DataContractModel, NonBlank


class AcademicItemKind(str, Enum):
    # Classify explicit source structure; do not infer academic meaning.
    # fmt: off
    GROUP = "group"              # Explicit structural container of other items.
    TITLE = "title"              # Separately represented heading or title.
    CODE = "code"                # Separately represented original source identifier.
    TOPIC = "topic"              # Explicitly named subject or content topic.
    REQUIREMENT = "requirement"  # Explicit prescribed learning or assessment outcome.
    COMPETENCY = "competency"    # Explicitly identified competency or capability.
    COURSE = "course"            # Explicitly identified course or programme of study.
    EXAMPLE = "example"          # Source-provided illustrative example or worked example.
    NOTE = "note"                # Explicit explanatory note, annotation or footnote.
    # fmt: on


class AcademicItem(DataContractModel):
    id: UUID5
    kind: AcademicItemKind
    content: NonBlank
