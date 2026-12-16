import json

import pytest
from pydantic import ValidationError

from core.data_contract import (
    AcademicContract,
    AcademicItem,
    AcademicRelationship,
    SourceContract,
    SourceVersion,
    SourceVersionRelationship,
    validate_json_array,
)

FORMATS = [
    ("source-versions", 2),
    ("source-version-relationships", 1),
    ("academic-items", 1),
    ("academic-relationships", 1),
]


@pytest.mark.parametrize(("schema", "version"), FORMATS)
def test_empty_array(schema, version):
    assert validate_json_array("[]", schema=schema, version=version) == []


@pytest.mark.parametrize(("schema", "version"), FORMATS)
@pytest.mark.parametrize("raw", ['{"records": []}', "null", "[{}]", "[null]"])
def test_rejects_invalid_array(schema, version, raw):
    with pytest.raises(ValidationError):
        validate_json_array(raw, schema=schema, version=version)


@pytest.mark.parametrize("version", [True, False, "1", "v1", 1.0, 0, -1, None, [], {}])
def test_rejects_invalid_version(version):
    with pytest.raises(ValueError, match="invalid_data_format"):
        validate_json_array("[]", schema="source-versions", version=version)


@pytest.mark.parametrize("schema", [None, 1, [], {}])
def test_rejects_non_string_schema(schema):
    with pytest.raises(ValueError, match="invalid_data_format"):
        validate_json_array("[]", schema=schema, version=1)


@pytest.mark.parametrize(("schema", "version"), FORMATS)
def test_rejects_unsupported_version_before_parsing(schema, version):
    with pytest.raises(ValueError, match="unsupported_data_format"):
        validate_json_array(b"invalid JSON", schema=schema, version=3 - version)


@pytest.mark.parametrize(
    "schema", ["", "sources", "Sources", "sources ", "sources-v1", "batch-plan", "unknown"]
)
def test_rejects_unknown_schema(schema):
    with pytest.raises(ValueError, match="unsupported_data_format"):
        validate_json_array("[]", schema=schema, version=1)


def test_release_labels_remain_independent_of_format_version():
    rows = [
        {
            "id": str(SourceContract.create_version_id("provider", label)),
            "sourceKey": "provider",
            "title": "Provider",
            "version": label,
            "rights": {
                "license": None,
                "attribution": None,
                "restrictions": None,
                "reference": None,
            },
            "files": [],
        }
        for label in ("v1.17.0", "2023", "1")
    ]
    raw = json.dumps(rows).encode()

    versions = validate_json_array(raw, schema="source-versions", version=2)
    assert all(isinstance(record, SourceVersion) for record in versions)
    assert [record.model_dump(mode="json", by_alias=True) for record in versions] == rows

    rows[1]["title"] = " "
    with pytest.raises(ValidationError) as error:
        validate_json_array(json.dumps(rows), schema="source-versions", version=2)
    assert error.value.errors()[0]["loc"] == (1, "title")


def test_academic_items_preserve_original_content():
    version = SourceContract.create_version_id("publisher", "2023")
    item_id = AcademicContract.create_item_id(version, "title")
    row = {"id": str(item_id), "kind": "title", "content": "  Математика  "}
    (item,) = validate_json_array(json.dumps([row]), schema="academic-items", version=1)
    assert isinstance(item, AcademicItem)
    assert item.content == row["content"]


@pytest.mark.parametrize(
    ("schema", "service", "model", "other"),
    [
        (
            "academic-relationships",
            AcademicContract,
            AcademicRelationship,
            "source-version-relationships",
        ),
        (
            "source-version-relationships",
            SourceContract,
            SourceVersionRelationship,
            "academic-relationships",
        ),
    ],
)
def test_same_endpoint_fields_use_distinct_relationship_contracts(schema, service, model, other):
    a, b = [SourceContract.create_version_id(key, "1") for key in ("a", "b")]
    edge = model(id=service.create_relationship_id(a, b), sourceId=a, targetId=b)
    raw = json.dumps([edge.model_dump(mode="json", by_alias=True)])

    assert validate_json_array(raw, schema=schema, version=1) == [edge]
    with pytest.raises(ValidationError, match="invalid_relationship_id"):
        validate_json_array(raw, schema=other, version=1)
