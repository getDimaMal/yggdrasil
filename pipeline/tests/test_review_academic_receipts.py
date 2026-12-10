import unittest
from review_academic_receipts import frozen_receipt_views
from review_academic_publication import AcademicFixtureStore
from review_academic_plan import RESERVED_TOKENS
from review_adapters import ValidationError
from review_git_store import GENESIS, REMOTE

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
