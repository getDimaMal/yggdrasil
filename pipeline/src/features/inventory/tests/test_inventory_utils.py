import json

import pytest

from features.inventory import encode_stored_json, object_sha256


def test_json_round_trip_and_digest_reproducibility():
    a = {"b": [1, True, None], "a": "λ"}
    b = {"a": "λ", "b": [1, True, None]}

    assert encode_stored_json(a) == encode_stored_json(b)
    assert json.loads(encode_stored_json(a)) == a
    assert object_sha256(a) == object_sha256(b)

    with pytest.raises(ValueError):
        encode_stored_json({"invalid": float("nan")})
