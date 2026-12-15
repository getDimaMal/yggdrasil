"""Independent fixed-vector checks of the current scientific request contract."""

import json

import pytest
from features.auditor.protocols import academic_alignment
from features.auditor.tests.fixtures import EXPERIMENT, profile_document
from features.auditor.tests.profile_fixture import (
    CONTROL_VECTORS,
    PROTOCOL_SHA256,
    SYNTHETIC_PAYLOAD_SHA256,
    SYNTHETIC_REQUEST_SHA256,
    VALIDATOR_IDS,
    digest,
)


def test_preserves_protocol_and_validator_identities():
    _, protocol_hash = EXPERIMENT.get_protocol()
    assert protocol_hash == PROTOCOL_SHA256
    assert tuple(EXPERIMENT.get_validators()) == VALIDATOR_IDS


@pytest.mark.parametrize("validator_id", VALIDATOR_IDS)
@pytest.mark.parametrize("scope", ["synthetic", "fixture_alignment"])
def test_preserves_request_bytes_for_all_validators(validator_id, scope):
    task_id = "synthetic-addition-v1"
    payload = {
        "left": {
            "requirement": {
                "id": "A",
                "code": "A",
                "grades": "2",
                "description": "Add two integers.",
            },
            "ancestors_by_distance": [],
        },
        "right": {
            "requirement": {
                "id": "B",
                "code": "B",
                "grades": "2",
                "description": "Compute the sum of two integers.",
            },
            "ancestors_by_distance": [],
        },
    }
    synthetic = EXPERIMENT.prepare_synthetic(validator_id)
    assert json.loads(json.loads(synthetic.body)["messages"][1]["content"]) == payload
    prepared = EXPERIMENT.prepare(validator_id, task_id, payload, ("A", "B"), ("A", "B"), scope)
    assert len(prepared.body) == 2343
    assert digest(prepared.body) == SYNTHETIC_REQUEST_SHA256[validator_id]
    assert prepared.identity["request_sha256"] == SYNTHETIC_REQUEST_SHA256[validator_id]
    assert prepared.identity["payload_sha256"] == SYNTHETIC_PAYLOAD_SHA256
    assert prepared.identity["protocol_sha256"] == PROTOCOL_SHA256
    assert synthetic.body == prepared.body


def test_binds_all_twelve_pinned_request_identities():
    contexts, attempts = EXPERIMENT.build_receipt_contexts()
    assert (len(contexts), len(attempts)) == (12, 12)
    expected_hashes = {request_hash for _, _, hashes in CONTROL_VECTORS for request_hash in hashes}
    assert set(contexts) == expected_hashes
    actual_hashes = [attempt["identity"]["request_sha256"] for attempt in attempts]
    assert actual_hashes == sorted(expected_hashes)
    requests = profile_document()["preparation"]["requests"]
    assert {row["request_sha256"] for row in requests} == expected_hashes


@pytest.mark.parametrize(
    ("task_digest", "payload_digest", "validator_id", "request_hash"),
    [
        (task_digest, payload_digest, validator_id, request_hash)
        for task_digest, payload_digest, hashes in CONTROL_VECTORS
        for validator_id, request_hash in zip(VALIDATOR_IDS, hashes)
    ],
)
def test_pinned_request_identity(task_digest, payload_digest, validator_id, request_hash):
    contexts, _ = EXPERIMENT.build_receipt_contexts()
    identity = contexts[request_hash].identity
    assert identity["task_id"] == "alignment-v2:" + task_digest
    assert identity["validator_id"] == validator_id
    assert identity["payload_sha256"] == payload_digest


def test_build_task_matches_independent_task_ids():
    for task, (task_digest, _, _) in zip(EXPERIMENT.get_tasks(), CONTROL_VECTORS):
        built = academic_alignment.build_task(task["left"], task["right"])
        assert built["task_id"] == "alignment-v2:" + task_digest
        assert built == task
