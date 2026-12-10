"""Exact owner approval record for the bounded Groq pilot.

The record is a documented owner assertion, not an account API attestation.
Only trusted owner publication on the protected ref and independent claim
consumption can admit execution. Missing account confirmation blocks launch.
"""
from datetime import datetime, timezone
from review_academic_plan import RESERVED_TOKENS, MINUTE_TOKENS, DAILY_TOKENS
from review_academic_receipts import frozen_receipt_views
from review_adapters import digest, encode
from review_ledger import HEX, ID, require, utc

SCHEMA="yggdrasil-ygg046-owner-approval-v1"
FIELDS={"schema","activation_id","revision","approved_at","expires_at","owner",
        "rights_ref","account_ref","environment_ref","paid_budget","requests",
        "reserved_tokens","minute_tokens","daily_tokens_available",
        "daily_requests_available","exclusive_account_window","public_subset_only","publish_normalized_results"}

def validate_approval(record,*,now=None):
    require(isinstance(record,dict) and set(record)==FIELDS
        and record["schema"]==SCHEMA and record["owner"]=="getDimaMal","owner_approval")
    require(all(isinstance(record[k],str) and ID.fullmatch(record[k])
        and not any(x in record[k].lower() for x in ("fixture","not-authorized","rehearsal","offline"))
        for k in ("activation_id","rights_ref","account_ref","environment_ref")),
        "owner_approval_reference")
    require(isinstance(record["revision"],str) and HEX.fullmatch(record["revision"]),
            "owner_approval_revision")
    current=datetime.now(timezone.utc) if now is None else utc(now)
    approved,expiry=utc(record["approved_at"]),utc(record["expires_at"])
    require(approved<=current<expiry and 0<(expiry-approved).total_seconds()<=3600,
            "owner_approval_window")
    require(all(type(record[k]) is int for k in ("paid_budget","requests","reserved_tokens",
        "minute_tokens","daily_tokens_available","daily_requests_available"))
        and record["paid_budget"]==0 and record["requests"]==8
        and record["reserved_tokens"]==RESERVED_TOKENS and record["minute_tokens"]==MINUTE_TOKENS
        and RESERVED_TOKENS<=record["daily_tokens_available"]<=DAILY_TOKENS
        and 8<=record["daily_requests_available"]<=1000
        and record["exclusive_account_window"] is True and record["public_subset_only"] is True
        and record["publish_normalized_results"] is True,
        "owner_approval_budget")
    return record

def plan_from_approval(record,*,now=None):
    validate_approval(record,now=now)
    _,attempts=frozen_receipt_views()
    return {"schema":"yggdrasil-batch-reservation-v1","activation_id":record["activation_id"],
        "approval_ref":"owner-approval-"+digest(encode(record)),"rights_ref":record["rights_ref"],
        "revision":record["revision"],"expires_at":utc(record["expires_at"]).isoformat(),
        "paid_budget":0,"scope":"frozen_wa_va",
        "provider_budgets":{"groq":{"requests":8,"tokens":RESERVED_TOKENS}},
        "attempts":attempts}

def live_config(record,reservation_commit,*,now=None):
    require(isinstance(reservation_commit,str) and HEX.fullmatch(reservation_commit),
            "academic_reservation_head")
    return encode({"approval":record,"plan":plan_from_approval(record,now=now),
                   "reservation_commit":reservation_commit})
