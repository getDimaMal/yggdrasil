import unittest
from wa_ccss_lexical import lexical_rank, make_reference, evaluate, code_key


class LexicalTests(unittest.TestCase):
    def test_ranking_and_no_zero_match(self):
        corpus = {"a": "solve linear equations", "b": "calculate circle area"}
        result = lexical_rank(corpus, {"q": "linear equations", "z": "unrelated"})
        self.assertEqual(result["q"][0][0], "a")
        self.assertEqual(result["z"], [])
        self.assertEqual(result, lexical_rank(corpus, {"q": "linear equations", "z": "unrelated"}))

    def test_reference_exclusion(self):
        nodes = [{"id":"a","statement_code":"CCSS.Math.Content.6.EE.1"},
                 {"id":"b","statement_code":"6.EE.2"},
                 {"id":"c","statement_code":"6.EE.2"}]
        rows = [{"status":"resolved","wa_codes":"W","ccss_codes":"6.EE.1"},
                {"status":"resolved","wa_codes":"W","ccss_codes":"6.EE.2"},
                {"status":"review","wa_codes":"W","ccss_codes":"6.EE.1"},
                {"status":"resolved","wa_codes":"W;X","ccss_codes":"6.EE.1"}]
        ref, excluded = make_reference(rows, {"W":"synthetic"}, nodes)
        self.assertEqual(ref, {"W":{"a"}})
        self.assertEqual(sum(excluded.values()),3)

    def test_metrics(self):
        metrics, rows = evaluate({"q":[("b",1),("a",0.5)]},{"q":{"a","c"}})
        self.assertEqual(metrics["hit_at_1"],0)
        self.assertEqual(metrics["hit_at_5"],1)
        self.assertEqual(metrics["recall_at_5"],0.5)
        self.assertEqual(metrics["rr_at_10"],0.5)

    def test_prefix(self):
        self.assertEqual(code_key(" CCSS.Math.Content.6.EE.1 "), "6.EE.1")


if __name__ == "__main__":
    unittest.main()
