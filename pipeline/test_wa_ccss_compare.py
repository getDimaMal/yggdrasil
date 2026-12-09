import unittest
from wa_ccss_compare import bm25_rank, fuse, paired_hits, compare


class CompareTests(unittest.TestCase):
    def test_bm25(self):
        corpus = {"a": "solve linear equations", "b": "calculate circle area"}
        queries = {"q": "linear equations", "z": "unrelated"}
        result = bm25_rank(corpus, queries)
        self.assertEqual(result["q"][0][0], "a")
        self.assertEqual(result["z"], [])
        self.assertEqual(result, bm25_rank(corpus, queries))

    def test_fusion(self):
        a = {"q": [("a", 1), ("b", .5)]}
        b = {"q": [("c", 1), ("b", .5)]}
        self.assertEqual(fuse(a, b)["q"][0][0], "b")
        self.assertEqual(fuse(a, b), fuse(b, a))

    def test_paired(self):
        first = {"a": [("x", 1)], "b": [("z", 1)]}
        second = {"a": [("z", 1)], "b": [("x", 1)]}
        self.assertEqual(paired_hits(first, second, {"a":{"x"}, "b":{"x"}}, 1),
                         {"both_hit":0, "baseline_only":1, "candidate_only":1, "neither_hit":0})

    def test_common_reference(self):
        metrics, paired, rows, rankings = compare(
            {"a":"linear equations", "b":"circle area"},
            {"q":"linear equations"}, {"q":{"a"}})
        self.assertEqual(set(metrics), {"tfidf", "bm25", "rrf_top10"})
        self.assertTrue(all(m["hit_at_1"] == 1 for m in metrics.values()))
        self.assertEqual(set(rankings), set(rows))


if __name__ == "__main__":
    unittest.main()
