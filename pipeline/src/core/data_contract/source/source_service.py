from uuid import UUID

from ..data_contract_utils import PROJECT_NAMESPACE, create_id, validate_graph, validate_unique_ids
from .source_model import Source
from .source_version_model import SourceVersion
from .source_version_relationship_model import SourceVersionRelationship


class SourceService:
    @staticmethod
    def create_source_id(key: str) -> UUID:
        return create_id(PROJECT_NAMESPACE, key, error="empty_source_key")

    @staticmethod
    def create_version_id(source_id: UUID, version: str) -> UUID:
        return SourceVersion.create_id(source_id, version)

    @staticmethod
    def create_relationship_id(source_id: UUID, target_id: UUID) -> UUID:
        return SourceVersionRelationship.create_id(source_id, target_id)

    @staticmethod
    def validate(
        sources: list[Source],
        versions: list[SourceVersion],
        relationships: list[SourceVersionRelationship],
    ) -> None:
        source_ids = validate_unique_ids(sources)
        version_ids = validate_unique_ids(versions)

        for version in versions:
            if version.source_id not in source_ids:
                raise ValueError("unknown_source")

        validate_graph(version_ids, relationships)
