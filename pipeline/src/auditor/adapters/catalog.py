"""Current catalog resolution and reviewed credential destination allowlist."""
from pathlib import Path
from auditor.models.contracts import ValidationError
from auditor.models.catalog import parse_catalog, resolve_validator
from auditor.config.loaders import _read_config, load_reviewed_providers

CONFIG = Path(__file__).parents[1] / "config"

def _reviewed_providers():
    # Parse the independently pinned file, not caller-supplied catalog rows.
    providers, _ = parse_catalog(load_reviewed_providers(), {})
    return providers


def credential_names():
    """Names reserved by reviewed credential destination contracts."""
    return tuple(provider.key_name for provider in _reviewed_providers().values())


def load_catalog(provider_rows, model_rows, *, historical=False):
    """Historical rows are data, never authority to execute a request."""
    if historical:
        return parse_catalog(provider_rows, model_rows)
    reviewed = _reviewed_providers()

    def check_provider(provider):
        if reviewed.get(provider.id) != provider:
            raise ValidationError("config_provider")

    return parse_catalog(provider_rows, model_rows, provider_check=check_provider)


def load_active_catalog(directory=None):
    directory = CONFIG if directory is None else Path(directory)
    return load_catalog(_read_config(directory / "providers.json"),
                        _read_config(directory / "models.json"))


def configured_validator(*, validator_id, model_id, protocol_id, max_output, catalog=None):
    providers, models = load_active_catalog() if catalog is None else catalog
    return resolve_validator(providers, models, validator_id=validator_id,
                             model_id=model_id, protocol_id=protocol_id, max_output=max_output)


def check_destination(provider):
    if _reviewed_providers().get(provider.id) != provider:
        raise ValidationError("transport_provider")
