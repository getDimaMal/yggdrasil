import unittest
from learning_commons_frameworks import build, grades, CC_BY


def node(**kw):
    return {"license": CC_BY, "attributionStatement": "Synthetic attribution",
            "description": "Synthetic statement", **kw}


def edge(i, a, b, **kw):
    return {"id": i, "source_id": a, "target_id": b,
            "properties": node(**kw)}


class FrameworkTests(unittest.TestCase):
    def test_hierarchy_and_metadata(self):
        records, edges, review, counts = build(
            {"r": node(), "a": node(gradeLevel='["6"]'), "b": node(), "unused": node()},
            [edge("e1", "r", "a"), edge("e2", "a", "b")], {"r": "test"})
        self.assertEqual(len(records), 3)
        self.assertEqual(len(edges), 2)
        self.assertEqual(review, [])
        self.assertEqual(counts["test"]["exported_nodes"], 3)
        self.assertFalse(any("description" in r for r in records))

    def test_cycle(self):
        with self.assertRaisesRegex(ValueError, "Cycle"):
            build({"r": node(), "a": node()},
                  [edge("e1", "r", "a"), edge("e2", "a", "r")], {"r": "test"})

    def test_missing_child(self):
        with self.assertRaisesRegex(ValueError, "Dangling"):
            build({"r": node()}, [edge("e1", "r", "missing")], {"r": "test"})

    def test_rights(self):
        records, edges, review, _ = build(
            {"r": node(), "a": node(), "b": node(license="restricted")},
            [edge("e1", "r", "a"), edge("e2", "a", "b")], {"r": "test"})
        self.assertEqual(len(records), 2)
        self.assertEqual(len(edges), 1)
        self.assertEqual(len(review), 2)

    def test_grade_array(self):
        self.assertEqual(grades({"gradeLevel": '["6","7"]'}), "6;7")
        self.assertEqual(grades({"gradeLevel": ["6"]}), "6")
        self.assertEqual(grades({}), "")


if __name__ == "__main__":
    unittest.main()
