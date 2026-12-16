from uuid import uuid5

import pytest
from core.data_contract import (
    AcademicContract,
    AcademicItem,
    AcademicItemKind,
    AcademicRelationship,
    SourceContract,
)
from pydantic import ValidationError


def _academic_edge(source, target):
    id_ = AcademicContract.create_relationship_id(source, target)
    return AcademicRelationship(id=id_, sourceId=source, targetId=target)


@pytest.fixture
def academic_items():
    version = SourceContract.create_version_id("fixture", "1")
    items = []
    for key in ("section", "subsection", "requirement"):
        id_ = AcademicContract.create_item_id(version, key)
        items.append(AcademicItem(id=id_, kind=AcademicItemKind.GROUP, content=key))
    return items


def test_academic_graph(academic_items):
    a, b, c = [item.id for item in academic_items]
    AcademicContract.validate(academic_items, [_academic_edge(a, b), _academic_edge(b, c)])


def test_rejects_invalid_academic_graph(academic_items):
    a, b, c = [item.id for item in academic_items]
    edge = _academic_edge(a, b)

    with pytest.raises(ValueError, match="duplicate_id"):
        AcademicContract.validate([*academic_items, academic_items[0]], [])
    with pytest.raises(ValueError, match="duplicate_id"):
        AcademicContract.validate(academic_items, [edge, edge])
    with pytest.raises(ValueError, match="unknown_relationship_endpoint"):
        version = SourceContract.create_version_id("fixture", "1")
        missing = AcademicContract.create_item_id(version, "missing")
        AcademicContract.validate(academic_items, [_academic_edge(a, missing)])
    with pytest.raises(ValueError, match="relationship_cycle"):
        edges = [edge, _academic_edge(b, c), _academic_edge(c, a)]
        AcademicContract.validate(academic_items, edges)


def test_create_item_id():
    version = SourceContract.create_version_id("publisher", "2024")
    item = AcademicContract.create_item_id(version, "section/1")
    assert item == uuid5(version, "section/1")
    assert item != AcademicContract.create_item_id(version, "section/2")
    other_version = SourceContract.create_version_id("publisher", "2025")
    assert item != AcademicContract.create_item_id(other_version, "section/1")


def test_create_relationship_id(academic_items):
    a, b, _ = [item.id for item in academic_items]
    relationship = AcademicContract.create_relationship_id(a, b)
    assert relationship != AcademicContract.create_relationship_id(b, a)
    assert relationship != SourceContract.create_relationship_id(a, b)


@pytest.mark.parametrize("value", ["", " ", None, 1])
def test_invalid_item_key(value):
    with pytest.raises(ValueError, match="empty_occurrence_key"):
        AcademicContract.create_item_id(SourceContract.create_version_id("fixture", "1"), value)


def test_rejects_self_relationship(academic_items):
    id_ = academic_items[0].id
    with pytest.raises(ValidationError, match="self_relationship"):
        _academic_edge(id_, id_)


def test_rejects_wrong_relationship_id(academic_items):
    a, b, wrong = [item.id for item in academic_items]
    with pytest.raises(ValidationError, match="invalid_relationship_id"):
        AcademicRelationship(id=wrong, sourceId=a, targetId=b)
