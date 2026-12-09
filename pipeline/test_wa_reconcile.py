import unittest
from wa_reconcile import CASE_ROOT, reconcile, code_key

A, B, C = "a"*64, "b"*64, "c"*64


def x(i, code, digest):
    return dict(id=i, external_id=code, statement_sha256=digest,
                grade_or_course="6", source_sheet="test", source_row=1)


def c(i, code, digest, alt="", root=CASE_ROOT, kind="Standard"):
    return dict(id=i, statement_code=code, alternate_code=alt, description_sha256=digest,
                case_uuid=i, framework_id=root, normalized_type=kind)


class ReconcileTests(unittest.TestCase):
    def test_all_classes(self):
        xs = [x("1","A",A), x("2","B",B), x("3","C",C),
              x("4","D",A), x("5","E",B), x("6","F","d"*64)]
        cs = [c("a","a",A), c("b","B",A), c("c","C",C),
              c("d","C",C), c("e","D",C), c("f","Q",B),
              c("g","E",B,root="other")]
        r = reconcile(xs,cs)
        self.assertEqual([v["status"] for v in r["reconciliation.json"]],
                         ["code_and_hash_unique","code_hash_conflict",
                          "code_and_hash_multiple","code_hash_conflict",
                          "hash_only","unmatched"])
        self.assertEqual(r["summary.json"]["nodes_merged"],0)
        self.assertEqual(r,reconcile(xs,cs))

    def test_alternate_code(self):
        result = reconcile([x("1","X",A)],[c("a","Y",A,"x")])
        self.assertEqual(result["reconciliation.json"][0]["status"],"code_and_hash_unique")

    def test_code_only(self):
        result = reconcile([x("1","X",A)],[c("a","X",B)])
        self.assertEqual(result["reconciliation.json"][0]["status"],"code_only")

    def test_no_grouping_match(self):
        with self.assertRaisesRegex(ValueError,"No comparable"):
            reconcile([x("1","X",A)],[c("a","X",A,kind="Standard Grouping")])

    def test_code_normalization_conservative(self):
        self.assertEqual(code_key(" A.1 "), "a.1")
        self.assertNotEqual(code_key("A-1"), code_key("A.1"))


if __name__ == "__main__":
    unittest.main()
