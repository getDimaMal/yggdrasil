import tempfile
from pathlib import Path

import pytest
from features.inventory import DataInventoryService


@pytest.mark.parametrize(
    "alias", ["data/current.json", "data/../secret", "/outside", "data\\old.json"]
)
def test_index_rejects_ambiguous_and_unsafe_aliases(alias):
    with pytest.raises(ValueError):
        DataInventoryService.build_path_index(
            [{"path": "data/current.json", "previous_paths": [alias]}]
        )


def test_resolution_rejects_unknown_collision_and_symlink():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        inventory = DataInventoryService(root)
        (root / "data").mkdir()
        current = root / "data/current.json"
        current.write_text("{}")
        index = {"data/old.json": "data/current.json", "data/current.json": "data/current.json"}
        assert inventory.resolve_path("data/old.json", index=index) == current
        with pytest.raises(ValueError, match="unknown_data_path"):
            inventory.resolve_path("data/missing.json", index=index)
        (root / "data/old.json").write_text("{}")
        with pytest.raises(ValueError, match="ambiguous_data_path"):
            inventory.resolve_path("data/old.json", index=index)
        current.unlink()
        current.symlink_to(root / "outside.json")
        with pytest.raises(ValueError, match="unsafe_data_path"):
            inventory.resolve_path("data/current.json", index=index)


def test_empty_inventory_rejects_unregistered_file(tmp_path):
    inventory = DataInventoryService(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data/new.json").write_text("{}")
    with pytest.raises(ValueError, match="unknown_data_path"):
        inventory.resolve_path("data/new.json")


def test_local_manifest_rejects_duplicate_keys(tmp_path):
    inventory = DataInventoryService(tmp_path)
    owner = tmp_path / "data/studies/example/experiments/run"
    owner.mkdir(parents=True)
    (owner / "manifest.json").write_text('{"schema":"experiment-inventory","schema":"duplicate"}')
    with pytest.raises(ValueError, match="duplicate_manifest_key"):
        inventory.load_inventory()
