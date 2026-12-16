from uuid import UUID, uuid5

PROJECT_NAMESPACE = UUID("85f20762-1798-5594-a210-5000bc25865f")


def source_id(key: str) -> UUID:
    if not isinstance(key, str) or not key.strip():
        raise ValueError("empty_source_key")
    return uuid5(PROJECT_NAMESPACE, key)


def source_version_id(source: UUID, version: str) -> UUID:
    if not isinstance(version, str) or not version.strip():
        raise ValueError("empty_version")
    return uuid5(source, version)


def academic_item_id(version: UUID, occurrence_key: str) -> UUID:
    if not isinstance(occurrence_key, str) or not occurrence_key.strip():
        raise ValueError("empty_occurrence_key")
    return uuid5(version, occurrence_key)


def academic_relationship_id(source: UUID, target: UUID) -> UUID:
    return uuid5(PROJECT_NAMESPACE, f"academic-relationship:{source}:{target}")


def source_version_relationship_id(source: UUID, target: UUID) -> UUID:
    return uuid5(PROJECT_NAMESPACE, f"source-version-relationship:{source}:{target}")
