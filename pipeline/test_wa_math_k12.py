import unittest
from wa_math_k12 import normalize_sheet, normalize_crosswalk, K8, HS
from knowledge_models import serialize_table


class K12Tests(unittest.TestCase):
    def test_k8(self):
        rows = [(), ("Full Code", "Grade Level", "Domain", "2026 Mathematics Standard"),
                ("K.T.1", "Kindergarten", "Domain A", "Synthetic"),
                ("6.T.1", 6, "Domain B", "Synthetic"),
                ("bad", None, None, None)]
        out, review = normalize_sheet(rows, K8, "K-8")
        self.assertEqual([r["grade_or_course"] for r in out], ["K", "6"])
        self.assertEqual(len(review), 1)
        self.assertNotIn("Synthetic", str(out))

    def test_high_school_course(self):
        rows = [("Full Code", "Course", "Domain", "2026 Mathematics Standard"),
                ("HS.T.1", "Geometry", "Domain A", "Synthetic")]
        out, review = normalize_sheet(rows, HS, "High school")
        self.assertEqual(out[0]["grade_or_course"], "Geometry")
        self.assertEqual(review, [])

    def test_crosswalk_preserves_groups(self):
        rows = [("Grade Level", "Common Core Code", "2026 Math Standard Code"),
                (6, "6.EE.A.1;6.EE.A.2", "WA.1,WA.2"),
                (6, "6.EE.A.3", "UNKNOWN")]
        out, review = normalize_crosswalk(rows, {"WA.1", "WA.2"})
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["wa_codes"], "WA.1;WA.2")
        self.assertEqual(out[0]["status"], "resolved")
        self.assertEqual(out[1]["status"], "review")
        self.assertEqual(len(review), 1)

    def test_unknown_header(self):
        with self.assertRaisesRegex(ValueError, "Required headers"):
            normalize_sheet([("unknown",)], HS, "High school")

    def test_serialization(self):
        rows = [{"x": "a,b", "y": 3}]
        self.assertEqual(serialize_table("test", rows, ("x", "y")),
                         serialize_table("test", rows, ("x", "y")))


if __name__ == "__main__":
    unittest.main()
