from uuid import uuid5

import pytest
from core.data_contract import (
    AcademicItem,
    AcademicItemKind,
    AcademicRelationship,
    AcademicService,
    SourceService,
)
from pydantic import ValidationError


def _academic_edge(source, target):
    id_ = AcademicService.create_relationship_id(source, target)
    return AcademicRelationship(id=id_, sourceId=source, targetId=target)


@pytest.fixture
def academic_items():
    version = SourceService.create_version_id(SourceService.create_source_id("fixture"), "1")
    items = []
    for key in ("section", "subsection", "requirement"):
        id_ = AcademicService.create_item_id(version, key)
        items.append(AcademicItem(id=id_, kind=AcademicItemKind.GROUP, content=key))
    return items


def test_academic_graph(academic_items):
    a, b, c = [item.id for item in academic_items]
    AcademicService.validate(academic_items, [_academic_edge(a, b), _academic_edge(b, c)])


def test_rejects_invalid_academic_graph(academic_items):
    a, b, c = [item.id for item in academic_items]
    edge = _academic_edge(a, b)

    with pytest.raises(ValueError, match="duplicate_id"):
        AcademicService.validate([*academic_items, academic_items[0]], [])
    with pytest.raises(ValueError, match="duplicate_id"):
        AcademicService.validate(academic_items, [edge, edge])
    with pytest.raises(ValueError, match="unknown_relationship_endpoint"):
        missing = SourceService.create_source_id("missing")
        AcademicService.validate(academic_items, [_academic_edge(a, missing)])
    with pytest.raises(ValueError, match="relationship_cycle"):
        edges = [edge, _academic_edge(b, c), _academic_edge(c, a)]
        AcademicService.validate(academic_items, edges)


def test_create_item_id():
    version = SourceService.create_version_id(SourceService.create_source_id("publisher"), "2024")
    item = AcademicService.create_item_id(version, "section/1")
    assert item == uuid5(version, "section/1")
    assert item != AcademicService.create_item_id(version, "section/2")
    source = SourceService.create_source_id("publisher")
    other_version = SourceService.create_version_id(source, "2025")
    assert item != AcademicService.create_item_id(other_version, "section/1")


def test_create_relationship_id():
    a, b = [SourceService.create_source_id(key) for key in ("a", "b")]
    relationship = AcademicService.create_relationship_id(a, b)
    assert relationship != AcademicService.create_relationship_id(b, a)
    assert relationship != SourceService.create_relationship_id(a, b)


@pytest.mark.parametrize("value", ["", " ", None, 1])
def test_invalid_item_key(value):
    with pytest.raises(ValueError, match="empty_occurrence_key"):
        AcademicService.create_item_id(SourceService.create_source_id("fixture"), value)


def test_rejects_self_relationship():
    id_ = SourceService.create_source_id("self")
    with pytest.raises(ValidationError, match="self_relationship"):
        _academic_edge(id_, id_)


def test_rejects_wrong_relationship_id():
    with pytest.raises(ValidationError, match="invalid_relationship_id"):
        AcademicRelationship(
            id=SourceService.create_source_id("wrong"),
            sourceId=SourceService.create_source_id("a"),
            targetId=SourceService.create_source_id("b"),
        )
