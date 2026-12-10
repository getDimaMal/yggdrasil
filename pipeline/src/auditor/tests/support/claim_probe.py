"""Pure fixture verification of the durable claim binding; no remote CLI."""
import copy
from datetime import datetime, timezone

from auditor.tests.support.deployment import validate_gate
from auditor.models.integrity import require, utc

def verify_claim(plan, prepared, reservation, context, event, snapshot):
    head,state = snapshot
    require(len(state["batches"]) == 1,"probe_batch")
    batch = state["batches"][0]
    require("claim" in batch,"probe_claim_missing")
    claim = batch["claim"]
    prior = copy.deepcopy(state)
    del prior["batches"][0]["claim"]
    binding = validate_gate(plan,prepared,(reservation,prior),reservation,
                            context["revision"],event)
    require(head != reservation and claim["reservation_commit"] == reservation
            and claim["activation_sha"] == context["revision"]
            and claim["run_id"] == context["run_id"],"probe_claim_binding")
    require(utc(claim["claimed_at"]) <= datetime.now(timezone.utc) < utc(plan["expires_at"]),
            "probe_expiry")
    return {**binding,"claim_commit":head}
