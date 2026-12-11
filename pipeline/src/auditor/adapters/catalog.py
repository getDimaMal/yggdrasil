"""Resolve models and verify independently reviewed credential destinations."""
from auditor.models.contracts import ValidationError
from auditor.models.catalog import parse_catalog, resolve_validator
from auditor.config.loaders import load_reviewed_providers, load_reviewed_models


def _reviewed_providers(deployment):
    providers, _ = parse_catalog(load_reviewed_providers(deployment), {})
    return providers


def credential_names(deployment):
    return tuple(provider.key_name for provider in _reviewed_providers(deployment).values())


def load_catalog(provider_rows, model_rows, *, deployment=None, historical=False):
    """Historical rows are data, never authority to execute a request."""
    if historical:
        return parse_catalog(provider_rows, model_rows)
    reviewed = _reviewed_providers(deployment)

    def check_provider(provider):
        if reviewed.get(provider.id) != provider:
            raise ValidationError("config_provider")

    return parse_catalog(provider_rows, model_rows, provider_check=check_provider)


def load_active_catalog(deployment):
    return parse_catalog(load_reviewed_providers(deployment), load_reviewed_models(deployment))


def configured_validator(*, validator_id, model_id, protocol_id, max_output, catalog=None,
                         deployment=None):
    providers, models = load_active_catalog(deployment) if catalog is None else catalog
    return resolve_validator(providers, models, validator_id=validator_id,
                             model_id=model_id, protocol_id=protocol_id, max_output=max_output)


def check_destination(provider, *, deployment):
    if _reviewed_providers(deployment).get(provider.id) != provider:
        raise ValidationError("transport_provider")
