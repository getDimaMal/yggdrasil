"""Offline catalogs; real loaders verify independently pinned fixture bytes."""
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from auditor.models.integrity import digest


PROVIDERS = {
    "provider-a": {"endpoint": "https://provider-a.example/v1/chat",
                   "key_name": "PROVIDER_A_API_KEY"},
    "provider-b": {"endpoint": "https://provider-b.example/v2/chat",
                   "key_name": "PROVIDER_B_SECRET"},
}
MODELS = {
    "model-a": {"provider_id": "provider-a", "model_name": "fixture/model-a"},
    "model-b": {"provider_id": "provider-b", "model_name": "fixture/model-b"},
}


@contextmanager
def reviewed_catalog(providers=None, models=None):
    """Replace only the test trust anchor and input paths, not validation."""
    providers = PROVIDERS if providers is None else providers
    models = MODELS if models is None else models
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        path = root / "providers.json"
        raw = json.dumps(providers).encode()
        path.write_bytes(raw)
        (root / "models.json").write_text(json.dumps(models))
        pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
        with patch("auditor.config.loaders.PROVIDERS_CONFIG", path), \
             patch("auditor.config.loaders.PROVIDERS_BLOB", pin), \
             patch("auditor.adapters.catalog.CONFIG", root):
            yield root


@contextmanager
def historical_catalog():
    """Rehearse the frozen pilot independently of today's reviewed catalog."""
    from auditor.tests.support.experiment import HISTORICAL_CONFIG
    snapshot = json.loads(HISTORICAL_CONFIG.read_bytes())
    with reviewed_catalog(snapshot["providers"], snapshot["models"]) as root:
        yield root
