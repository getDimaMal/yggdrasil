"""Profile-bound owner approval metadata contract."""

from auditor.models.integrity import HEX, require

OWNER_APPROVAL_SCHEMA = "owner-approval"
OWNER_APPROVAL_VERSION = 2
OWNER_APPROVAL_FIELDS = {
    "schema",
    "version",
    "profile_blob",
    "activation_id",
    "revision",
    "approved_at",
    "expires_at",
    "owner",
    "rights_ref",
    "account_ref",
    "environment_ref",
    "paid_budget",
    "requests",
    "reserved_tokens",
    "minute_tokens",
    "daily_tokens_available",
    "daily_requests_available",
    "exclusive_account_window",
    "public_subset_only",
    "publish_normalized_results",
}


def validate_owner_approval_schema(record, *, expected_profile_blob):
    """Validate the single profile-bound metadata contract, not execution authority."""
    require(
        isinstance(expected_profile_blob, str) and HEX.fullmatch(expected_profile_blob),
        "owner_approval_profile",
    )
    require(
        isinstance(record, dict)
        and set(record) == OWNER_APPROVAL_FIELDS
        and record.get("schema") == OWNER_APPROVAL_SCHEMA
        and type(record.get("version")) is int
        and record["version"] == OWNER_APPROVAL_VERSION,
        "owner_approval",
    )
    require(record["profile_blob"] == expected_profile_blob, "owner_approval_profile")
    return record
