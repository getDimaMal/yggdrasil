from graphlib import CycleError, TopologicalSorter
from uuid import UUID, uuid5

PROJECT_NAMESPACE = UUID("85f20762-1798-5594-a210-5000bc25865f")


def create_id(namespace: UUID, key: str, *, error: str) -> UUID:
    if not isinstance(key, str) or not key.strip():
        raise ValueError(error)
    return uuid5(namespace, key)


def create_relationship_id(kind: str, source: UUID, target: UUID) -> UUID:
    return uuid5(PROJECT_NAMESPACE, f"{kind}:{source}:{target}")


def validate_unique_ids(records):
    ids = {record.id for record in records}
    if len(ids) != len(records):
        raise ValueError("duplicate_id")
    return ids


def validate_graph(ids, relationships):
    validate_unique_ids(relationships)
    graph = TopologicalSorter({id_: () for id_ in ids})

    for relationship in relationships:
        if relationship.source_id not in ids or relationship.target_id not in ids:
            raise ValueError("unknown_relationship_endpoint")
        graph.add(relationship.target_id, relationship.source_id)

    try:
        tuple(graph.static_order())
    except CycleError as error:
        raise ValueError("relationship_cycle") from error
