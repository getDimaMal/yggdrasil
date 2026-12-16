import json

import pytest
from pydantic import TypeAdapter, ValidationError

from core.data_contract import (
    AcademicItem,
    AcademicRelationship,
    Source,
    SourceService,
    SourceVersion,
    SourceVersionRelationship,
)

RECORD_TYPES = [
    AcademicItem,
    AcademicRelationship,
    Source,
    SourceVersion,
    SourceVersionRelationship,
]


@pytest.mark.parametrize("record_type", RECORD_TYPES)
def test_empty_array(record_type):
    assert TypeAdapter(list[record_type]).validate_json("[]", strict=True) == []


@pytest.mark.parametrize("record_type", RECORD_TYPES)
@pytest.mark.parametrize("raw", ['{"records": []}', "null", "[{}]", "[null]"])
def test_rejects_invalid_array(record_type, raw):
    with pytest.raises(ValidationError):
        TypeAdapter(list[record_type]).validate_json(raw, strict=True)


def test_source_array_preserves_order_and_validates_every_record():
    adapter = TypeAdapter(list[Source])
    rows = [{"id": str(SourceService.create_source_id(key)), "title": key} for key in ("B", "A")]

    sources = adapter.validate_json(json.dumps(rows), strict=True)
    assert json.loads(adapter.dump_json(sources)) == rows

    rows[1]["title"] = " "
    with pytest.raises(ValidationError) as error:
        adapter.validate_json(json.dumps(rows), strict=True)
    assert error.value.errors()[0]["loc"] == (1, "title")
