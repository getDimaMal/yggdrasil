import json
from uuid import uuid4

import pytest
from core.data_contract import AcademicContract, AcademicItem, AcademicItemKind, SourceContract
from pydantic import ValidationError


@pytest.mark.parametrize(
    ("kind", "content"),
    [
        ("group", "Number and algebra"),
        ("code", "6.NS.1"),
        ("requirement", "Compare fractions."),
        ("title", "Математика"),
        ("example", "计算 3/4 + 1/2"),
        ("note", "  Preserve original spacing.  "),
        ("course", "Algebra I"),
        ("topic", "Fractions"),
        ("competency", "Use mathematical reasoning"),
    ],
)
def test_json_round_trip(kind, content):
    id_ = AcademicContract.create_item_id(SourceContract.create_version_id("fixture", "1"), kind)
    raw = json.dumps({"id": str(id_), "kind": kind, "content": content}, ensure_ascii=False)
    item = AcademicItem.model_validate_json(raw)

    assert item.kind == AcademicItemKind(kind)
    assert item.content == content
    assert AcademicItem.model_validate_json(item.model_dump_json()) == item


@pytest.mark.parametrize(
    "change",
    [
        {"id": str(uuid4())},
        {"kind": "inferred-prerequisite"},
        {"content": 4},
        {"content": " "},
        {"content": None},
        {"unexpected": True},
    ],
)
def test_rejects_invalid_item(change):
    version = SourceContract.create_version_id("fixture", "1")
    id_ = AcademicContract.create_item_id(version, "item")
    row = {"id": str(id_), "kind": "title", "content": "Number"} | change
    with pytest.raises(ValidationError):
        AcademicItem.model_validate_json(json.dumps(row))
