from uuid import NAMESPACE_URL, uuid5

import pytest
from core.data_contract import (
    Rights,
    Source,
    SourceService,
    SourceVersion,
    SourceVersionRelationship,
)
from core.data_contract.data_contract_utils import PROJECT_NAMESPACE
from pydantic import ValidationError


def _version_edge(source, target):
    return SourceVersionRelationship(
        id=SourceService.create_relationship_id(source, target), sourceId=source, targetId=target
    )


def test_source_provenance_graph():
    keys = ("publisher", "provider")
    a, b = [Source(id=SourceService.create_source_id(key), title=key) for key in keys]
    rights = Rights(license=None, attribution=None, restrictions=None, reference=None)
    versions = [
        SourceVersion(
            id=SourceService.create_version_id(source.id, "1"),
            sourceId=source.id,
            version="1",
            rights=rights,
        )
        for source in (a, b)
    ]
    first, second = [version.id for version in versions]
    edge = _version_edge(first, second)

    SourceService.validate([a, b], versions, [edge])
    with pytest.raises(ValueError, match="unknown_source"):
        SourceService.validate([a], versions, [edge])
    with pytest.raises(ValueError, match="duplicate_id"):
        SourceService.validate([a, a, b], versions, [edge])
    with pytest.raises(ValueError, match="relationship_cycle"):
        SourceService.validate([a, b], versions, [edge, _version_edge(second, first)])


def test_deterministic_identity():
    source = SourceService.create_source_id("publisher")
    version = SourceService.create_version_id(source, "2024")
    assert PROJECT_NAMESPACE == uuid5(NAMESPACE_URL, "https://github.com/getDimaMal/yggdrasil")
    assert source == uuid5(PROJECT_NAMESPACE, "publisher")
    assert version == uuid5(source, "2024")
    assert SourceService.create_relationship_id(source, version) == uuid5(
        PROJECT_NAMESPACE, f"source-version-relationship:{source}:{version}"
    )


@pytest.mark.parametrize("value", ["", " ", None, 1])
def test_invalid_identity_keys(value):
    with pytest.raises(ValueError, match="empty_source_key"):
        SourceService.create_source_id(value)
    with pytest.raises(ValueError, match="empty_version"):
        SourceService.create_version_id(PROJECT_NAMESPACE, value)


def test_rejects_self_relationship():
    id_ = SourceService.create_source_id("self")
    with pytest.raises(ValidationError, match="self_relationship"):
        _version_edge(id_, id_)


def test_rejects_wrong_relationship_id():
    with pytest.raises(ValidationError, match="invalid_relationship_id"):
        SourceVersionRelationship(
            id=SourceService.create_source_id("wrong"),
            sourceId=SourceService.create_source_id("a"),
            targetId=SourceService.create_source_id("b"),
        )
