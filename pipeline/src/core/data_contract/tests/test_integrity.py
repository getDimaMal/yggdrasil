import pytest
from pydantic import ValidationError

from core.data_contract import (
    AcademicItem,
    AcademicItemKind,
    AcademicRelationship,
    Rights,
    Source,
    SourceVersion,
    SourceVersionRelationship,
    academic_item_id,
    academic_relationship_id,
    source_id,
    source_version_id,
    source_version_relationship_id,
    validate_academic_data,
    validate_sources,
)


def _academic_edge(source, target):
    return AcademicRelationship(
        id=academic_relationship_id(source, target), sourceId=source, targetId=target
    )


def _version_edge(source, target):
    return SourceVersionRelationship(
        id=source_version_relationship_id(source, target), sourceId=source, targetId=target
    )


@pytest.fixture
def academic_items():
    version = source_version_id(source_id("fixture"), "1")
    return [
        AcademicItem(id=academic_item_id(version, key), kind=AcademicItemKind.GROUP, content=key)
        for key in ("section", "subsection", "requirement")
    ]


def test_academic_graph(academic_items):
    a, b, c = [item.id for item in academic_items]
    validate_academic_data(academic_items, [_academic_edge(a, b), _academic_edge(b, c)])


def test_rejects_invalid_academic_graph(academic_items):
    a, b, c = [item.id for item in academic_items]
    edge = _academic_edge(a, b)

    with pytest.raises(ValueError, match="duplicate_id"):
        validate_academic_data([*academic_items, academic_items[0]], [])
    with pytest.raises(ValueError, match="duplicate_id"):
        validate_academic_data(academic_items, [edge, edge])
    with pytest.raises(ValueError, match="unknown_relationship_endpoint"):
        validate_academic_data(academic_items, [_academic_edge(a, source_id("missing"))])
    with pytest.raises(ValueError, match="relationship_cycle"):
        validate_academic_data(
            academic_items, [edge, _academic_edge(b, c), _academic_edge(c, a)]
        )


@pytest.mark.parametrize("model", [_academic_edge, _version_edge])
def test_rejects_self_relationship(model):
    id_ = source_id("self")
    with pytest.raises(ValidationError, match="self_relationship"):
        model(id_, id_)


@pytest.mark.parametrize("model", [AcademicRelationship, SourceVersionRelationship])
def test_rejects_wrong_relationship_id(model):
    with pytest.raises(ValidationError, match="invalid_relationship_id"):
        model(id=source_id("wrong"), sourceId=source_id("a"), targetId=source_id("b"))


def test_source_provenance_graph():
    a, b = [Source(id=source_id(key), title=key) for key in ("publisher", "provider")]
    rights = Rights(license=None, attribution=None, restrictions=None, reference=None)
    versions = [
        SourceVersion(
            id=source_version_id(source.id, "1"), sourceId=source.id, version="1", rights=rights
        )
        for source in (a, b)
    ]
    first, second = [version.id for version in versions]
    edge = _version_edge(first, second)

    validate_sources([a, b], versions, [edge])
    with pytest.raises(ValueError, match="unknown_source"):
        validate_sources([a], versions, [edge])
    with pytest.raises(ValueError, match="duplicate_id"):
        validate_sources([a, a, b], versions, [edge])
    with pytest.raises(ValueError, match="relationship_cycle"):
        validate_sources([a, b], versions, [edge, _version_edge(second, first)])
