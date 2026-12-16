from graphlib import CycleError, TopologicalSorter

from .academic_item_model import AcademicItem
from .academic_relationship_model import AcademicRelationship
from .source_model import Source
from .source_version_model import SourceVersion
from .source_version_relationship_model import SourceVersionRelationship


def _unique_ids(records):
    ids = {record.id for record in records}
    if len(ids) != len(records):
        raise ValueError("duplicate_id")
    return ids


def _validate_graph(ids, relationships):
    _unique_ids(relationships)
    graph = TopologicalSorter({id_: () for id_ in ids})

    for relationship in relationships:
        if relationship.source_id not in ids or relationship.target_id not in ids:
            raise ValueError("unknown_relationship_endpoint")
        graph.add(relationship.target_id, relationship.source_id)

    try:
        tuple(graph.static_order())
    except CycleError as error:
        raise ValueError("relationship_cycle") from error


def validate_sources(
    sources: list[Source],
    versions: list[SourceVersion],
    relationships: list[SourceVersionRelationship],
) -> None:
    source_ids = _unique_ids(sources)
    version_ids = _unique_ids(versions)

    for version in versions:
        if version.source_id not in source_ids:
            raise ValueError("unknown_source")

    _validate_graph(version_ids, relationships)


def validate_academic_data(
    items: list[AcademicItem], relationships: list[AcademicRelationship]
) -> None:
    _validate_graph(_unique_ids(items), relationships)
