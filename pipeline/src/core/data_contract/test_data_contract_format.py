import json

import pytest
from pydantic import ValidationError

from core.data_contract import (
    AcademicItem,
    AcademicRelationship,
    AcademicService,
    Source,
    SourceService,
    SourceVersion,
    SourceVersionRelationship,
    validate_json_array,
)

SCHEMAS = [
    "sources",
    "source-versions",
    "source-version-relationships",
    "academic-items",
    "academic-relationships",
]


@pytest.mark.parametrize("schema", SCHEMAS)
def test_empty_array(schema):
    assert validate_json_array("[]", schema=schema, version=1) == []


@pytest.mark.parametrize("schema", SCHEMAS)
@pytest.mark.parametrize("raw", ['{"records": []}', "null", "[{}]", "[null]"])
def test_rejects_invalid_array(schema, raw):
    with pytest.raises(ValidationError):
        validate_json_array(raw, schema=schema, version=1)


@pytest.mark.parametrize("version", [True, False, "1", "v1", 1.0, 0, -1, None, [], {}])
def test_rejects_invalid_version(version):
    with pytest.raises(ValueError, match="invalid_data_format"):
        validate_json_array("[]", schema="sources", version=version)


@pytest.mark.parametrize("schema", [None, 1, [], {}])
def test_rejects_non_string_schema(schema):
    with pytest.raises(ValueError, match="invalid_data_format"):
        validate_json_array("[]", schema=schema, version=1)


@pytest.mark.parametrize("schema", SCHEMAS)
def test_rejects_unsupported_version_before_parsing(schema):
    with pytest.raises(ValueError, match="unsupported_data_format"):
        validate_json_array(b"invalid JSON", schema=schema, version=2)


@pytest.mark.parametrize(
    "schema", ["", "Sources", "sources ", "sources-v1", "batch-plan", "unknown"]
)
def test_rejects_unknown_schema(schema):
    with pytest.raises(ValueError, match="unsupported_data_format"):
        validate_json_array("[]", schema=schema, version=1)


def test_source_array_preserves_order_and_validates_every_record():
    rows = [{"id": str(SourceService.create_source_id(key)), "title": key} for key in ("B", "A")]

    sources = validate_json_array(json.dumps(rows), schema="sources", version=1)
    assert all(isinstance(source, Source) for source in sources)
    assert [source.model_dump(mode="json") for source in sources] == rows

    rows[1]["title"] = " "
    with pytest.raises(ValidationError) as error:
        validate_json_array(json.dumps(rows), schema="sources", version=1)
    assert error.value.errors()[0]["loc"] == (1, "title")


def test_release_labels_remain_independent_of_format_version():
    source_id = SourceService.create_source_id("provider")
    rows = [
        {
            "id": str(SourceService.create_version_id(source_id, label)),
            "sourceId": str(source_id),
            "version": label,
            "rights": {
                "license": None,
                "attribution": None,
                "restrictions": None,
                "reference": None,
            },
        }
        for label in ("v1.17.0", "2023", "1")
    ]
    raw = json.dumps(rows).encode()

    versions = validate_json_array(raw, schema="source-versions", version=1)
    assert all(isinstance(record, SourceVersion) for record in versions)
    assert [record.model_dump(mode="json", by_alias=True) for record in versions] == rows

    with pytest.raises(ValidationError):
        validate_json_array(raw, schema="sources", version=1)


def test_academic_items_preserve_original_content():
    source = SourceService.create_source_id("publisher")
    version = SourceService.create_version_id(source, "2023")
    item_id = AcademicService.create_item_id(version, "title")
    row = {"id": str(item_id), "kind": "title", "content": "  Математика  "}
    (item,) = validate_json_array(json.dumps([row]), schema="academic-items", version=1)
    assert isinstance(item, AcademicItem)
    assert item.content == row["content"]


@pytest.mark.parametrize(
    ("schema", "service", "model", "other"),
    [
        (
            "academic-relationships",
            AcademicService,
            AcademicRelationship,
            "source-version-relationships",
        ),
        (
            "source-version-relationships",
            SourceService,
            SourceVersionRelationship,
            "academic-relationships",
        ),
    ],
)
def test_same_endpoint_fields_use_distinct_relationship_contracts(schema, service, model, other):
    a, b = [SourceService.create_source_id(key) for key in ("a", "b")]
    edge = model(id=service.create_relationship_id(a, b), sourceId=a, targetId=b)
    raw = json.dumps([edge.model_dump(mode="json", by_alias=True)])

    assert validate_json_array(raw, schema=schema, version=1) == [edge]
    with pytest.raises(ValidationError, match="invalid_relationship_id"):
        validate_json_array(raw, schema=other, version=1)
