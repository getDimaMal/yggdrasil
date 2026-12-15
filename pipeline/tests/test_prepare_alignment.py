"""Offline task projection; no external source acquisition."""

import json
import tempfile
import unittest
from pathlib import Path

from features.auditor.auditor_utils import ValidationError, digest, encode
from prepare_alignment import prepare, project_tasks


def context(ident):
    return {
        "node": {"id": ident, "framework_id": "framework-" + ident},
        "ancestors_by_distance": [],
    }


class TestProjectTasks(unittest.TestCase):
    def test_explicit_roles_preserve_context_and_input_order(self):
        rows = [
            {"task_id": "old-1", "source_a": context("A"), "source_b": context("B")},
            {"task_id": "old-2", "source_a": context("C"), "source_b": context("D")},
        ]
        output = project_tasks(rows, left_key="source_a", right_key="source_b")
        self.assertEqual(output, project_tasks(rows, left_key="source_a", right_key="source_b"))
        self.assertEqual(output[0]["left"], rows[0]["source_a"])
        self.assertEqual(output[1]["right"], rows[1]["source_b"])
        reverse = project_tasks(rows, left_key="source_b", right_key="source_a")
        self.assertNotEqual(output[0]["task_id"], reverse[0]["task_id"])
        self.assertEqual(reverse[0]["left"], output[0]["right"])
        self.assertNotIn("old-1", output[0]["task_id"])

    def test_rejects_ambiguous_roles_duplicates_and_extra_fields(self):
        row = {"a": context("A"), "b": context("B")}
        for rows, keys in (
            ([row], ("a", "a")),
            ([row], ("a", "missing")),
            ([row, row], ("a", "b")),
            ([dict(row, result={})], ("a", "b")),
        ):
            with self.subTest(rows=rows, keys=keys), self.assertRaises(ValidationError):
                project_tasks(rows, left_key=keys[0], right_key=keys[1])


class TestPrepare(unittest.TestCase):
    def test_pins_input_and_never_overwrites_output(self):
        raw = encode([{"a": context("A"), "b": context("B")}])
        with tempfile.TemporaryDirectory() as directory:
            src, dst = Path(directory) / "old.json", Path(directory) / "new.json"
            src.write_bytes(raw)
            with self.assertRaisesRegex(ValidationError, "alignment_input_digest"):
                prepare(src, dst, expected_sha256="0" * 64, left_key="a", right_key="b")
            self.assertFalse(dst.exists())
            report = prepare(src, dst, expected_sha256=digest(raw), left_key="a", right_key="b")
            self.assertEqual(src.read_bytes(), raw)
            self.assertEqual(report["tasks_sha256"], digest(dst.read_bytes()))
            self.assertTrue(dst.read_bytes().startswith(b"[\n  {\n"))
            self.assertTrue(dst.read_bytes().endswith(b"\n]\n"))
            self.assertEqual(json.loads(dst.read_bytes())[0]["left"], context("A"))
            self.assertIs(report["execution_authorized"], False)
            with self.assertRaises(FileExistsError):
                prepare(src, dst, expected_sha256=digest(raw), left_key="a", right_key="b")
