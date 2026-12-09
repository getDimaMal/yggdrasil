import unittest

from wa_math_grade6 import extract, serialize


def fixture(*rows):
    return [(), (), ("Full Code", "Grade Level", "Domain",
                     "2026 Mathematics Standard"), *rows]


class AdapterTests(unittest.TestCase):
    def test_filter_sort_and_export(self):
        records = extract(fixture(
            ("6.TEST.2", "Grade 6", "Algebra", "Synthetic statement B"),
            ("5.TEST.1", 5, "Algebra", "Not Grade 6"),
            ("6.TEST.1", 6, "Geometry", "Synthetic statement A")), 2)
        self.assertEqual([r["external_id"] for r in records],
                         ["6.TEST.1", "6.TEST.2"])
        self.assertEqual(records[0]["source_row"], 6)
        self.assertEqual(records[0]["grade"], 6)
        self.assertEqual(serialize(records), serialize(records))
        self.assertNotIn("Synthetic statement", serialize(records)["standards.json"])
        self.assertNotIn("Synthetic statement", serialize(records)["standards.csv"])

    def test_duplicate_rejected(self):
        row = ("6.TEST.1", 6, "Geometry", "Synthetic")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            extract(fixture(row, row), 2)

    def test_missing_statement_rejected(self):
        with self.assertRaisesRegex(ValueError, "Invalid"):
            extract(fixture(("6.TEST.1", 6, "Geometry", None)), 1)

    def test_wrong_count_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unexpected Grade 6 count"):
            extract(fixture(("6.TEST.1", 6, "Geometry", "Synthetic")), 2)

    def test_schema_drift_rejected(self):
        with self.assertRaisesRegex(ValueError, "header changed"):
            extract([(), (), ("Wrong", "Grade Level", "Domain",
                               "2026 Mathematics Standard")], 1)


if __name__ == "__main__":
    unittest.main()
