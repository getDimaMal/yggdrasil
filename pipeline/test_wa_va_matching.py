import unittest
from wa_va_matching import compare, grade_evidence, summarize_direction


def node(code, digest, grades="6"):
    return dict(statement_code=code, description_sha256=digest, grades=grades)


class WaVaTests(unittest.TestCase):
    def test_two_directions(self):
        wa={"w":node("W","a")}
        va={"v":node("V","a"),"x":node("X","b","7")}
        result=compare(wa,va,{"w":"linear equations"},
                       {"v":"linear equations","x":"circle area"})
        self.assertEqual(result["wa_to_va_review_queue.json"][0]["stratum"],
                         "identical_text_top1")
        self.assertEqual(result["va_to_wa_review_queue.json"][1]["stratum"],
                         "no_positive_lexical_score")
        self.assertEqual(result["summary.json"]["gaps_confirmed"],0)
        self.assertEqual(result,compare(wa,va,{"w":"linear equations"},
                         {"v":"linear equations","x":"circle area"}))

    def test_grade_labels(self):
        self.assertEqual(grade_evidence("6;7","7"),"overlap")
        self.assertEqual(grade_evidence("6","8"),"disjoint_labels")
        self.assertEqual(grade_evidence("","8"),"unknown")

    def test_reciprocity_and_sample(self):
        wa={"w":node("W","a")}
        va={"v":node("V","b")}
        summary,pairs,queue,sample=summarize_direction(
            wa,va,{"w":[("v",.5)]},{"v":[("w",.4)]})
        self.assertEqual(queue[0]["stratum"],"reciprocal_top1")
        self.assertEqual(sample,queue)
        self.assertEqual(summary["candidate_edges"],1)

    def test_missing_text_rejected(self):
        with self.assertRaisesRegex(ValueError,"Missing statement"):
            compare({"w":node("W","a")},{"v":node("V","b")},{},{"v":"test"})


if __name__=="__main__":
    unittest.main()
