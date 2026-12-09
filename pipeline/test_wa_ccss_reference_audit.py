import unittest
from wa_ccss_reference_audit import audit_rows
from wa_ccss_lexical import CCSS_ROOT


def wa(code, i, context, digest="same"):
    return dict(id=i, external_id=code, statement_sha256=digest,
                domain="Algebra", education_stage="High school", grade_or_course=context)


def cc(code, i, kind="Standard"):
    return dict(id=i, framework_id=CCSS_ROOT, normalized_type=kind,
                statement_code=code, alternate_code="", description_sha256="hash")


def old(row, w, c, status):
    return dict(source_row=row, wa_codes=w, ccss_codes=c, status=status)


class ReferenceAuditTests(unittest.TestCase):
    def test_recovers_repeated_contexts_and_classifies_unresolved(self):
        records = [wa("W","w1","ALG"), wa("W","w2","INT"), wa("X","x","ALG"),
                   wa("Y","y1","ALG"), wa("Y","y2","INT","different")]
        case = [cc("H.A.1","a"), cc("H.A.2","b"), cc("H.A.2","c"),
                cc("H.A.3","g","Standard Grouping")]
        maps = [old(1,"W","H.A.1","review"), old(2,"X","H.A.1","resolved"),
                old(3,"X","H.A.2","review"), old(4,"X","H.A.3","review"),
                old(5,"Y","H.A.1","review"), old(6,"X","","review")]
        raw = [(r["source_row"],[r["wa_codes"]],
                [r["ccss_codes"]] if r["ccss_codes"] else []) for r in maps]
        ranks = {"tfidf":{"W":[("a",1)],"X":[("a",1)]}}
        summary, rows, gold, lost = audit_rows(raw,records,case,maps,ranks)
        self.assertEqual(summary["eligible_rows"],2)
        self.assertEqual(summary["cohort_query_counts"]["newly_eligible_queries"],1)
        self.assertEqual(gold, {"W":["a"], "X":["a"]})
        self.assertEqual(lost,{})
        self.assertIn("ccss_code_ambiguous",rows[2]["reasons"])
        self.assertIn("ccss_nonstandard_target",rows[3]["reasons"])
        self.assertIn("wa_content_or_domain_conflict",rows[4]["reasons"])
        self.assertIn("ccss_missing_code",rows[5]["reasons"])

    def test_all_rows_must_be_preserved(self):
        with self.assertRaisesRegex(ValueError,"row coverage"):
            audit_rows([],[],[],[old(1,"W","C","review")],{"tfidf":{}})

    def test_missing_target_not_a_negative(self):
        summary, rows, gold, lost = audit_rows(
            [(1,["W"],["unknown"])], [wa("W","w","ALG")],
            [cc("H.A.1","a")], [old(1,"W","","review")],
            {"tfidf":{"W":[("a",1)]}})
        self.assertEqual(rows[0]["status"],"review")
        self.assertEqual(gold,{})
        self.assertIn("ccss_code_not_found",rows[0]["reasons"])


if __name__ == "__main__":
    unittest.main()
