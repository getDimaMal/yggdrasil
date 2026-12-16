import json

import pytest
from core.data_contract import Rights, Source, SourceService, SourceVersion
from pydantic import ValidationError


def test_source_and_version_round_trip():
    source = Source(id=SourceService.create_source_id("publisher"), title="Publisher")
    version = SourceVersion(
        id=SourceService.create_version_id(source.id, "2024"),
        sourceId=source.id,
        version="2024",
        rights=Rights(license=None, attribution=None, restrictions=None, reference=None),
    )

    assert Source.model_validate_json(source.model_dump_json()) == source
    assert SourceVersion.model_validate_json(version.model_dump_json(by_alias=True)) == version
    assert set(version.model_dump(by_alias=True)) == {"id", "sourceId", "version", "rights"}
    assert version.rights.license is None


@pytest.mark.parametrize(
    "change",
    [
        {"id": str(SourceService.create_source_id("wrong"))},
        {"version": 2024},
        {"rights": {"license": None}},
        {"rights": None},
        {"rights": {"license": 2, "attribution": None, "restrictions": None, "reference": None}},
        {"extra": True},
    ],
)
def test_invalid_source_version(change):
    id_ = SourceService.create_source_id("publisher")
    row = {
        "id": str(SourceService.create_version_id(id_, "2024")),
        "sourceId": str(id_),
        "version": "2024",
        "rights": {"license": None, "attribution": None, "restrictions": None, "reference": None},
    } | change
    with pytest.raises(ValidationError):
        SourceVersion.model_validate_json(json.dumps(row))
