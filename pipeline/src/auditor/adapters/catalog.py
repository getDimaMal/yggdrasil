"""Current catalog resolution and reviewed credential destination allowlist."""
from pathlib import Path
from types import MappingProxyType
from auditor.models.contracts import ValidationError
from auditor.models.catalog import parse_catalog, resolve_validator
from auditor.config.loaders import _read_config

CONFIG = Path(__file__).parents[1] / "config"

# Credential destinations are a security allowlist, not a model catalog.
# A new endpoint/credential pairing requires reviewed transport support.
_ALLOWED_CONNECTIONS = MappingProxyType({
    "groq": ("https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1/chat/completions", "OPENROUTER_API_KEY"),
})


def credential_names():
    """Names reserved by reviewed credential destination contracts."""
    return tuple(pair[1] for pair in _ALLOWED_CONNECTIONS.values())


def _check_catalog_provider(provider):
    if _ALLOWED_CONNECTIONS.get(provider.id) != (provider.endpoint, provider.key_name):
        raise ValidationError("config_provider")


def load_catalog(provider_rows, model_rows, *, historical=False):
    """Historical rows are data, never authority to execute a request."""
    return parse_catalog(provider_rows, model_rows,
                         provider_check=None if historical else _check_catalog_provider)


def load_active_catalog(directory=None):
    directory = CONFIG if directory is None else Path(directory)
    return load_catalog(_read_config(directory / "providers.json"),
                        _read_config(directory / "models.json"))


def configured_validator(*, validator_id, model_id, protocol_id, max_output, catalog=None):
    providers, models = load_active_catalog() if catalog is None else catalog
    return resolve_validator(providers, models, validator_id=validator_id,
                             model_id=model_id, protocol_id=protocol_id, max_output=max_output)


def check_destination(provider):
    if _ALLOWED_CONNECTIONS.get(provider.id) != (provider.endpoint, provider.key_name):
        raise ValidationError("transport_provider")
