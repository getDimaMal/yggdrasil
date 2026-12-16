from uuid import UUID

from ..data_contract_utils import create_id, validate_graph, validate_unique_ids
from .academic_item_model import AcademicItem
from .academic_relationship_model import AcademicRelationship


class AcademicService:
    @staticmethod
    def create_item_id(version_id: UUID, occurrence_key: str) -> UUID:
        return create_id(version_id, occurrence_key, error="empty_occurrence_key")

    @staticmethod
    def create_relationship_id(source_id: UUID, target_id: UUID) -> UUID:
        return AcademicRelationship.create_id(source_id, target_id)

    @staticmethod
    def validate(items: list[AcademicItem], relationships: list[AcademicRelationship]) -> None:
        validate_graph(validate_unique_ids(items), relationships)
