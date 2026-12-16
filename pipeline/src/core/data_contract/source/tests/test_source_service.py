from uuid import NAMESPACE_URL, uuid5

import pytest
from core.data_contract import Rights, SourceService, SourceVersion, SourceVersionRelationship
from core.data_contract.data_contract_utils import PROJECT_NAMESPACE
from pydantic import ValidationError


def _version_edge(source, target):
    return SourceVersionRelationship(
        id=SourceService.create_relationship_id(source, target), sourceId=source, targetId=target
    )


def test_source_provenance_graph():
    keys = ("publisher", "provider")
    rights = Rights(license=None, attribution=None, restrictions=None, reference=None)
    versions = [
        SourceVersion(
            id=SourceService.create_version_id(key, "1"),
            sourceKey=key,
            title=key,
            version="1",
            rights=rights,
            files=(),
        )
        for key in keys
    ]
    first, second = [version.id for version in versions]
    edge = _version_edge(first, second)

    SourceService.validate(versions, [edge])
    with pytest.raises(ValueError, match="unknown_relationship_endpoint"):
        SourceService.validate(versions[:1], [edge])
    with pytest.raises(ValueError, match="duplicate_id"):
        SourceService.validate([*versions, versions[0]], [edge])
    with pytest.raises(ValueError, match="relationship_cycle"):
        SourceService.validate(versions, [edge, _version_edge(second, first)])


def test_deterministic_identity():
    version = SourceService.create_version_id("publisher", "2024")
    assert PROJECT_NAMESPACE == uuid5(NAMESPACE_URL, "https://github.com/getDimaMal/yggdrasil")
    assert version == uuid5(uuid5(PROJECT_NAMESPACE, "publisher"), "2024")
    previous = SourceService.create_version_id("publisher", "2023")
    assert SourceService.create_relationship_id(previous, version) == uuid5(
        PROJECT_NAMESPACE, f"source-version-relationship:{previous}:{version}"
    )


@pytest.mark.parametrize("value", ["", " ", None, 1])
def test_invalid_identity_keys(value):
    with pytest.raises(ValueError, match="empty_source_key"):
        SourceService.create_version_id(value, "2024")
    with pytest.raises(ValueError, match="empty_version"):
        SourceService.create_version_id("publisher", value)


def test_rejects_self_relationship():
    id_ = SourceService.create_version_id("self", "1")
    with pytest.raises(ValidationError, match="self_relationship"):
        _version_edge(id_, id_)


def test_rejects_wrong_relationship_id():
    with pytest.raises(ValidationError, match="invalid_relationship_id"):
        SourceVersionRelationship(
            id=SourceService.create_version_id("wrong", "1"),
            sourceId=SourceService.create_version_id("a", "1"),
            targetId=SourceService.create_version_id("b", "1"),
        )
