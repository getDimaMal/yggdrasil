import unittest
from wa_ccss_code_diagnosis import diagnose, canonical_text, code_shape


def prior(row, code, reasons=None):
    return {"source_row": row, "wa_code": code,
            "reasons": reasons if reasons is not None else ["ccss_code_not_found"],
            "status": "eligible" if reasons == [] else "review",
            "ccss_resolution": [{"status": "ccss_code_not_found"}]}


def case(ident, code):
    return {"id": ident, "statement_code": code, "alternate_code": ""}


class DiagnosisTests(unittest.TestCase):
    def test_unique_text_is_only_provisional(self):
        raw = [(1, ["W"], ["missing"], "Solve  x = 2."),
               (2, ["X"], ["missing"], "Solve x = 3."),
               (3, ["Y"], ["missing"], "Unrelated.")]
        audit = [prior(1,"W"), prior(2,"X"), prior(3,"Y")]
        nodes = [case("a","6.EE.1"), case("b","6.EE.2"), case("c","6.EE.3")]
        texts = {"a":"Solve x = 2.", "b":"Solve x = 3.", "c":"Solve x = 3."}
        rankings = {"tfidf":{"W":[("a",1)],"X":[("b",1)],"Y":[]}}
        report, rows, ref = diagnose(raw,audit,nodes,texts,rankings)
        self.assertEqual(ref, {"W":["a"]})
        self.assertEqual(report["provisional_metrics"]["tfidf"]["hit_at_1"],1)
        self.assertFalse(report["accepted_reference_changed"])
        self.assertEqual(rows[0]["classification"],"unique_whitespace_normalized_text")
        self.assertEqual(rows[1]["classification"],"ambiguous_text")
        self.assertEqual(rows[2]["classification"],"no_exact_text_candidate")
        self.assertTrue(all(row["status"]=="review" for row in rows))

    def test_conflict_and_multiple_codes_remain_unresolved(self):
        raw = [(1,["W"],["missing"],"Same"),
               (2,["X"],["missing","other"],"Same")]
        audit = [prior(1,"W",["ccss_code_not_found","wa_content_or_domain_conflict"]),
                 prior(2,"X")]
        audit[1]["ccss_resolution"] *= 2
        report, rows, ref = diagnose(raw,audit,[case("a","C")],{"a":"Same"},
                                      {"tfidf":{"W":[],"X":[]}})
        self.assertEqual(ref,{})
        self.assertEqual(report["text_evidence_classes"],{"unique_exact_text":2})

    def test_math_not_normalized_away(self):
        self.assertNotEqual(canonical_text("x < 2"),canonical_text("x > 2"))
        self.assertNotEqual(canonical_text("not equal"),canonical_text("equal"))
        self.assertEqual(code_shape("6.EE.A.1"),"N.A.A.N")


if __name__ == "__main__":
    unittest.main()
