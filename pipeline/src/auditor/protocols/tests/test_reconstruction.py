import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from auditor.protocols.wa_va_multi_agent_v1 import load_frozen_preparation, verify_reconstruction, EVIDENCE, RESERVED_TOKENS
from auditor.protocols.wa_va_multi_agent_v1 import frozen_receipt_views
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


class AcademicReceiptTests(unittest.TestCase):
    def test_exact_frozen_metadata(self):
        views,attempts=frozen_receipt_views()
        self.assertEqual(len(views),8)
        self.assertEqual(sum(a["reserved_tokens"] for a in attempts),RESERVED_TOKENS)
        for a in attempts:
            p=views[a["identity"]["request_sha256"]]
            self.assertEqual(p.identity,a["identity"])
            self.assertTrue(set(p.primary_ids)<=set(p.evidence_ids))
            self.assertFalse(hasattr(p,"body"))
