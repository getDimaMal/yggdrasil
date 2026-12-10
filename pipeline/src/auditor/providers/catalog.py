"""Explicit provider and model catalogs; no import-time reads or secrets."""
import hashlib
import json
import re
from pathlib import Path
from types import MappingProxyType
from auditor.contracts import Provider, Model, Validator, ValidationError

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


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError("config_duplicate_key")
        result[key] = value
    return result


def _read_config(path, *, expected_blob=None):
    try:
        raw = path.read_bytes()
        if not 0 < len(raw) <= 100_000:
            raise ValidationError("config_size")
        if expected_blob is not None:
            actual = hashlib.sha256(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
            if actual != expected_blob:
                raise ValidationError("historical_config_digest")
        return json.loads(raw, object_pairs_hook=_unique_object)
    except ValidationError:
        raise
    except (OSError, ValueError, TypeError):
        raise ValidationError("config_read") from None


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", value)


def load_catalog(provider_rows, model_rows, *, historical=False):
    """Validate structure; active catalogs also enforce current destinations.

    Historical snapshots are data, never authority to execute a request.
    """
    if not isinstance(provider_rows, dict) or not isinstance(model_rows, dict):
        raise ValidationError("config_schema")
    providers = {}
    for ident, row in provider_rows.items():
        if (not _identifier(ident) or not isinstance(row, dict)
                or set(row) != {"endpoint", "key_name"}
                or not isinstance(row["endpoint"], str)
                or not re.fullmatch(r"https://[^\s/?#@]+(?:/[^\s?#]*)?", row["endpoint"])
                or not isinstance(row["key_name"], str)
                or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", row["key_name"])):
            raise ValidationError("config_provider")
        provider = Provider(ident, row["endpoint"], row["key_name"])
        if not historical and _ALLOWED_CONNECTIONS.get(ident) != (provider.endpoint, provider.key_name):
            raise ValidationError("config_provider")
        providers[ident] = provider
    models = {}
    seen = set()
    for ident, row in model_rows.items():
        if (not _identifier(ident) or not isinstance(row, dict)
                or set(row) != {"provider_id", "model_name"}
                or not isinstance(row["provider_id"], str)
                or row["provider_id"] not in providers
                or not isinstance(row["model_name"], str)
                or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,200}", row["model_name"])):
            raise ValidationError("config_model")
        key = (row["provider_id"], row["model_name"])
        if key in seen:
            raise ValidationError("config_duplicate_model")
        seen.add(key)
        models[ident] = Model(ident, *key)
    return MappingProxyType(providers), MappingProxyType(models)


def resolve_validator(providers, models, *, validator_id, model_id, protocol_id, max_output):
    """Resolve a reviewed specification; this is not execution authority."""
    if (not _identifier(validator_id) or not _identifier(model_id)
            or model_id not in models or not _identifier(protocol_id)
            or type(max_output) is not int or not 0 < max_output <= 32768):
        raise ValidationError("config_validator")
    model = models[model_id]
    return Validator(validator_id, model, providers[model.provider_id], protocol_id, max_output)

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
