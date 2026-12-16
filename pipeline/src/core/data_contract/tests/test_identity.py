from uuid import NAMESPACE_URL, uuid5

import pytest

from core.data_contract import (
    PROJECT_NAMESPACE,
    academic_item_id,
    academic_relationship_id,
    source_id,
    source_version_id,
    source_version_relationship_id,
)


def test_namespace_is_frozen():
    assert PROJECT_NAMESPACE == uuid5(NAMESPACE_URL, "https://github.com/getDimaMal/yggdrasil")


def test_deterministic_identity():
    source = source_id("publisher")
    version = source_version_id(source, "2024")
    item = academic_item_id(version, "section/1")

    assert source == uuid5(PROJECT_NAMESPACE, "publisher")
    assert version == uuid5(source, "2024")
    assert item == uuid5(version, "section/1")
    assert item != academic_item_id(source_version_id(source, "2025"), "section/1")
    assert item != academic_item_id(version, "section/2")
    assert academic_relationship_id(source, version) != academic_relationship_id(version, source)
    assert academic_relationship_id(source, version) != source_version_relationship_id(
        source, version
    )


@pytest.mark.parametrize("value", ["", " ", None, 1])
def test_invalid_identity_keys(value):
    with pytest.raises(ValueError):
        source_id(value)
    with pytest.raises(ValueError):
        source_version_id(PROJECT_NAMESPACE, value)
    with pytest.raises(ValueError):
        academic_item_id(PROJECT_NAMESPACE, value)
