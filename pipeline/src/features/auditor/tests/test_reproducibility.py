"""Independent fixed-vector checks of the current scientific request contract."""

import json
import unittest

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


class TestReproducibility(unittest.TestCase):
    def test_preserves_request_bytes_for_all_validators(self):
        protocol, protocol_hash = EXPERIMENT.get_protocol()
        self.assertEqual(protocol_hash, PROTOCOL_SHA256)
        self.assertEqual(tuple(EXPERIMENT.get_validators()), VALIDATOR_IDS)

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
        for validator_id in VALIDATOR_IDS:
            synthetic = EXPERIMENT.prepare_synthetic(validator_id)
            self.assertEqual(
                json.loads(json.loads(synthetic.body)["messages"][1]["content"]), payload
            )
            for scope in ("synthetic", "fixture_alignment"):
                with self.subTest(validator=validator_id, scope=scope):
                    prepared = EXPERIMENT.prepare(
                        validator_id, task_id, payload, ("A", "B"), ("A", "B"), scope
                    )
                    self.assertEqual(len(prepared.body), 2343)
                    self.assertEqual(digest(prepared.body), SYNTHETIC_REQUEST_SHA256[validator_id])
                    self.assertEqual(
                        prepared.identity["request_sha256"], SYNTHETIC_REQUEST_SHA256[validator_id]
                    )
                    self.assertEqual(prepared.identity["payload_sha256"], SYNTHETIC_PAYLOAD_SHA256)
                    self.assertEqual(prepared.identity["protocol_sha256"], PROTOCOL_SHA256)
                    self.assertEqual(synthetic.body, prepared.body)

    def test_binds_all_twelve_pinned_request_identities(self):
        contexts, attempts = EXPERIMENT.build_receipt_contexts()
        self.assertEqual((len(contexts), len(attempts)), (12, 12))
        expected_hashes = {
            request_hash for _, _, hashes in CONTROL_VECTORS for request_hash in hashes
        }
        self.assertEqual(set(contexts), expected_hashes)
        for task_digest, payload_digest, hashes in CONTROL_VECTORS:
            for validator_id, request_hash in zip(VALIDATOR_IDS, hashes):
                identity = contexts[request_hash].identity
                with self.subTest(request=request_hash):
                    self.assertEqual(identity["task_id"], "alignment-v2:" + task_digest)
                    self.assertEqual(identity["validator_id"], validator_id)
                    self.assertEqual(identity["payload_sha256"], payload_digest)
        self.assertEqual(
            [attempt["identity"]["request_sha256"] for attempt in attempts], sorted(expected_hashes)
        )
        self.assertEqual(
            {row["request_sha256"] for row in profile_document()["preparation"]["requests"]},
            expected_hashes,
        )

    def test_build_task_matches_independent_task_ids(self):
        for task, (task_digest, _, _) in zip(EXPERIMENT.get_tasks(), CONTROL_VECTORS):
            built = academic_alignment.build_task(task["left"], task["right"])
            self.assertEqual(built["task_id"], "alignment-v2:" + task_digest)
            self.assertEqual(built, task)
