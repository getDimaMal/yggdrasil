import hashlib
from datetime import datetime, timezone

import pytest
from auditor.auditor_utils import ValidationError, digest, encode, positive, require, utc


def test_canonical_encoding_preserves_exact_utf8_bytes():
    value = {"b": [1, True, None], "a": "λ"}
    expected = '{"a": "λ", "b": [1, true, null]}'.encode("utf-8")

    assert encode(value) == expected
    assert digest(expected) == hashlib.sha256(expected).hexdigest()

    with pytest.raises(ValueError):
        encode({"invalid": float("nan")})


def test_validation_preserves_error_type_and_code():
    require(True, "fixture")

    with pytest.raises(ValidationError, match="^fixture$"):
        require(False, "fixture")


def test_positive_requires_an_integer():
    assert positive(1)
    assert not positive(True)
    assert not positive(0)
    assert not positive(-1)
    assert not positive(1.0)


def test_utc_requires_timezone_and_normalizes_offset():
    assert utc("2026-01-02T03:04:05+02:00") == datetime(2026, 1, 2, 1, 4, 5, tzinfo=timezone.utc)

    for value in ("2026-01-02T03:04:05", "invalid", None):
        with pytest.raises(ValidationError, match="^invalid_expiry$"):
            utc(value)
