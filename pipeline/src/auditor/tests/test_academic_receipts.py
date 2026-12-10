import unittest
from auditor.protocols.wa_va_multi_agent_v1 import frozen_receipt_views
from auditor.tests.support.academic_publication import AcademicFixtureStore
from auditor.protocols.wa_va_multi_agent_v1 import RESERVED_TOKENS
from auditor.models.contracts import ValidationError
from auditor.tests.support.deployment import GENESIS, REMOTE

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
    def test_production_remote_rejected(self):
        with self.assertRaisesRegex(ValidationError,"academic_publication_local_only"):
            AcademicFixtureStore(remote=REMOTE,genesis=GENESIS)
