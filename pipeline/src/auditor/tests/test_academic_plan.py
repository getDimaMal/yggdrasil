import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from auditor.services.planning import candidate_plan
from auditor.protocols.wa_va_multi_agent_v1 import load_frozen_preparation, verify_reconstruction, EVIDENCE, RESERVED_TOKENS
from auditor.protocols.wa_va_multi_agent_v1 import prepare_synthetic
from auditor.models.contracts import ValidationError

class AcademicPlanTests(unittest.TestCase):
    def test_pinned_manifest(self):
        report = load_frozen_preparation()
        self.assertEqual(len(report["new_requests"]), 8)
        self.assertEqual(sum(r["reserved_tokens"] for r in report["new_requests"]), RESERVED_TOKENS)
        self.assertEqual(verify_reconstruction(report), report)
        self.assertFalse(report["execution_authorized"])

    def test_modified_evidence_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "changed.json"
            path.write_bytes(EVIDENCE.read_bytes() + b" ")
            with patch("auditor.protocols.wa_va_multi_agent_v1.EVIDENCE", path):
                with self.assertRaisesRegex(ValidationError, "academic_evidence_digest"):
                    load_frozen_preparation()

    def test_changed_reconstruction_rejected(self):
        for field in ("request_sha256", "reserved_tokens", "payload_sha256"):
            report = copy.deepcopy(load_frozen_preparation())
            report["new_requests"][0][field] = "changed"
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValidationError, "academic_reconstruction_mismatch"):
                    verify_reconstruction(report)

    def test_missing_or_synthetic_requests_rejected(self):
        p = prepare_synthetic("groq_qwen")
        kwargs = dict(activation_id="offline-fixture", approval_ref="fixture",
                      rights_ref="fixture", revision="a"*64,
                      expires_at="2099-01-01T00:00:00+00:00")
        with self.assertRaisesRegex(ValidationError, "academic_request_set"):
            candidate_plan([p], **kwargs)
        with self.assertRaisesRegex(ValidationError, "academic_request_binding"):
            candidate_plan([p]*8, **kwargs)
