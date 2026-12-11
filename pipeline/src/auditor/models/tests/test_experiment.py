import unittest
from dataclasses import replace
from auditor.models.integrity import ValidationError
from auditor.tests.fixtures import EXPERIMENT


class TestExecutionPolicy(unittest.TestCase):
    def test_init_rejects_invalid_size_limits(self):
        for field, invalid in (("max_request_bytes", 6001),
                               ("max_response_bytes", 1000001),
                               ("max_result_bytes", 100001),
                               ("max_request_bytes", True),
                               ("max_response_bytes", 0)):
            with self.subTest(field=field, invalid=invalid):
                with self.assertRaisesRegex(ValidationError, "profile_size_limits"):
                    replace(EXPERIMENT.profile.policy, **{field: invalid})
