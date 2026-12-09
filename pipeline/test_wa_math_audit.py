import unittest
from wa_math_audit import audit


def record(code, context, digest, row, domain="Algebra"):
    return {"external_id": code, "id": f"{code}:{row}",
            "education_stage": "High school", "grade_or_course": context,
            "statement_sha256": digest, "domain": domain}


def mapping(row, codes, status="review"):
    return {"source_row": row, "wa_codes": codes, "ccss_codes": "H.A.1",
            "status": status}


class AuditTests(unittest.TestCase):
    def test_repeat_context_and_conflict(self):
        rows = [record("A", "ALG", "x", 1), record("A", "INT", "x", 2),
                record("B", "ALG", "x", 3), record("B", "INT", "y", 4),
                record("C", "ALG", "x", 5), record("C", "ALG", "x", 6),
                record("D", "ALG", "x", 7)]
        maps = [mapping(1, "A"), mapping(2, "B"), mapping(3, "C"),
                mapping(4, "D", "resolved"), mapping(5, "A")]
        review = {"standard_rows": {}, "crosswalk_rows": [
            {"row": r, "reason": "ambiguous_wa_identifier"} for r in (1, 2, 3, 5)
        ] + [{"row": 5, "reason": "unresolved_or_missing_code"}]}
        result = audit(rows, maps, review)
        self.assertEqual([r["status"] for r in result["crosswalk_audit.json"]],
                         ["source_identity_candidate", "review", "review",
                          "structurally_resolved", "review"])
        self.assertEqual(result["audit_summary.json"]["source_occurrences"], 7)
        self.assertEqual(result["audit_summary.json"]["source_occurrences_deleted"], 0)
        self.assertEqual(result["audit_summary.json"]["remaining_review_items"], 5)
        self.assertEqual(result, audit(rows, maps, review))

    def test_domain_difference_is_conflict(self):
        rows = [record("A", "ALG", "x", 1),
                record("A", "INT", "x", 2, "Geometry")]
        result = audit(rows, [], {"standard_rows": {}, "crosswalk_rows": []})
        self.assertEqual(result["identity_candidates.json"][0]["classification"],
                         "content_or_domain_conflict")

    def test_unknown_issue_stays_in_review(self):
        result = audit([record("A", "ALG", "x", 1)], [mapping(1, "A")],
                       {"standard_rows": {}, "crosswalk_rows": []})
        self.assertEqual(result["crosswalk_audit.json"][0]["status"], "review")


if __name__ == "__main__":
    unittest.main()
