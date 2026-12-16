import json

import pytest
from pydantic import ValidationError

from core.data_contract import (
    AcademicItemCollection,
    AcademicRelationshipCollection,
    SourceCollection,
    SourceVersionCollection,
    SourceVersionRelationshipCollection,
)

COLLECTIONS = [
    (AcademicItemCollection, "academic-item"),
    (AcademicRelationshipCollection, "academic-relationship"),
    (SourceCollection, "source"),
    (SourceVersionCollection, "source-version"),
    (SourceVersionRelationshipCollection, "source-version-relationship"),
]


@pytest.mark.parametrize(("model", "schema"), COLLECTIONS)
def test_supported_collection(model, schema):
    raw = json.dumps({"schema": schema, "version": 1, "records": []})
    result = model.model_validate_json(raw)
    assert json.loads(result.model_dump_json(by_alias=True)) == json.loads(raw)


@pytest.mark.parametrize(("model", "schema"), COLLECTIONS)
@pytest.mark.parametrize("version", [True, False, "1", 1.0, 0, -1, 2, None])
def test_rejects_unsupported_versions(model, schema, version):
    with pytest.raises(ValidationError):
        model.model_validate_json(json.dumps({"schema": schema, "version": version, "records": []}))


@pytest.mark.parametrize(("model", "schema"), COLLECTIONS)
@pytest.mark.parametrize("change", [{"schema": "unknown"}, {"records": {}}, {"extra": True}])
def test_rejects_invalid_collection(model, schema, change):
    raw = {"schema": schema, "version": 1, "records": []} | change
    with pytest.raises(ValidationError):
        model.model_validate_json(json.dumps(raw))
