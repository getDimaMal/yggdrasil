from uuid import UUID

from ..data_contract_utils import validate_graph, validate_unique_ids
from .source_models import SourceVersion, SourceVersionRelationship


class SourceContract:
    @staticmethod
    def create_version_id(source_key: str, version: str) -> UUID:
        return SourceVersion.create_id(source_key, version)

    @staticmethod
    def create_relationship_id(source_id: UUID, target_id: UUID) -> UUID:
        return SourceVersionRelationship.create_id(source_id, target_id)

    @staticmethod
    def validate(
        versions: list[SourceVersion], relationships: list[SourceVersionRelationship]
    ) -> None:
        validate_graph(validate_unique_ids(versions), relationships)
