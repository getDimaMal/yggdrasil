"""Shared Auditor serialization, hashing and validation utilities."""

import hashlib
import json
import re
from datetime import datetime, timezone


class ValidationError(ValueError):
    """Fixed diagnostic, not provider data."""


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def git_blob_digest(raw):
    return digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)


HEX = re.compile(r"[0-9a-f]{64}")
ID = re.compile(r"[A-Za-z0-9_.:-]{1,160}")


def require(condition, code):
    if not condition:
        raise ValidationError(code)


def utc(value):
    try:
        d = datetime.fromisoformat(value)
        if d.tzinfo is None:
            raise ValueError()
        return d.astimezone(timezone.utc)
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("invalid_expiry") from None


def positive(n):
    return type(n) is int and n > 0
