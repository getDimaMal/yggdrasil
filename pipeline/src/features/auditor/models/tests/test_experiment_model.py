from dataclasses import replace

import pytest

from features.auditor.auditor_utils import ValidationError
from features.auditor.tests.fixtures import EXPERIMENT


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("max_request_bytes", 6001),
        ("max_response_bytes", 1000001),
        ("max_result_bytes", 100001),
        ("max_request_bytes", True),
        ("max_response_bytes", 0),
    ],
)
def test_init_rejects_invalid_size_limits(field, invalid):
    with pytest.raises(ValidationError, match="profile_size_limits"):
        replace(EXPERIMENT.profile.policy, **{field: invalid})
