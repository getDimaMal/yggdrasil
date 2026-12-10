"""End-to-end controller harness for a local Git remote and offline fixtures.

No production Git writes, HTTP client, API credentials, actual workflow
entrypoint or externally transferable execution permission. Only the
process receiving a fresh, successful claim continues to its mock callback.
"""
from pathlib import Path
from datetime import datetime, timezone

from auditor.models.integrity import digest, encode
from auditor.tests.support.deployment import validate_gate
from auditor.tests.support.execution import _simulate_claimed
from auditor.storages.store import GitReservationStore
from auditor.tests.support.deployment import pilot_store
from auditor.models.integrity import require, utc

def run_local_mock(*, store, plan, prepared, reservation_commit,
                   activation_sha, event, ledger_path, mock_transport):
    """Verify -> consume -> re-read -> execute, in the same trusted process.

    A failure after consumption burns the reservation. Never accept a
    recovered receipt or create a fresh claim to resume the same batch.
    This is not remote-runner authentication or an inference capability.
    """
    require(type(store) is GitReservationStore
            and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir(), "local_mock_only")
    # Freeze the caller's inputs before the claim; no mutable plan sharing.
    import json
    plan = json.loads(encode(plan))
    event = json.loads(encode(event))
    prepared = tuple(prepared)
    require(not Path(ledger_path).exists(), "mock_ledger_exists")
    before = store.read()
    binding = validate_gate(plan, prepared, before, reservation_commit,
                            activation_sha, event)
    claim = store.claim(plan=plan, prepared=prepared,
                        reservation_commit=reservation_commit,
                        activation_sha=activation_sha, event=event,
                        publication_approved=True)
    require(set(claim) == set(binding) | {"claim_commit", "claim_nonce", "state_sha256"}
            and all(claim[k] == v for k,v in binding.items()), "controller_claim_binding")
    head,state = store.read()
    require(head == claim["claim_commit"] and digest(encode(state)) == claim["state_sha256"],
            "controller_claim_readback")
    batch = state["batches"][-1]
    require(batch["plan_hash"] == binding["plan_sha256"]
            and batch["claim"]["reservation_commit"] == reservation_commit
            and batch["claim"]["activation_sha"] == activation_sha
            and batch["claim"]["run_id"] == event["run_id"]
            and batch["claim"]["nonce"] == claim["claim_nonce"],
            "controller_claim_binding")
    require(datetime.now(timezone.utc) < utc(plan["expires_at"]), "gate_expiry")
    result = _simulate_claimed(plan, prepared,
                               {**binding,"claim_commit":head},
                               ledger_path, mock_transport)
    return result
