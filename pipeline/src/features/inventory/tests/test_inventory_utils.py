import json
import unittest

from features.inventory import encode_stored_json, object_sha256


class TestInventoryUtils(unittest.TestCase):
    def test_json_round_trip_and_digest_reproducibility(self):
        a = {"b": [1, True, None], "a": "λ"}
        b = {"a": "λ", "b": [1, True, None]}
        self.assertEqual(encode_stored_json(a), encode_stored_json(b))
        self.assertEqual(json.loads(encode_stored_json(a)), a)
        self.assertEqual(object_sha256(a), object_sha256(b))
        with self.assertRaises(ValueError):
            encode_stored_json({"invalid": float("nan")})
