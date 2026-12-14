"""Bounded source acquisition and metadata verification without network access."""

import unittest
from hashlib import sha256
from io import BytesIO
from unittest.mock import patch

from auditor.adapters import learning_commons as source
from auditor.models.integrity import ValidationError


class Response(BytesIO):
    def geturl(self):
        return "https://example.invalid/export"


class TestLearningCommons(unittest.TestCase):
    def test_stream_checks_exact_digest_and_line_limit(self):
        raw = b'{"identifier":"node"}\n'
        url = "https://example.invalid/export"
        rows = []
        with patch.object(source.urllib.request, "urlopen", return_value=Response(raw)):
            self.assertEqual(
                source.stream_frozen_source(rows.append, sha256(raw).hexdigest(), url=url)[
                    "size_bytes"
                ],
                len(raw),
            )
        self.assertEqual(rows, [{"identifier": "node"}])
        with patch.object(source.urllib.request, "urlopen", return_value=Response(raw)):
            with self.assertRaisesRegex(ValueError, "Pinned source digest mismatch"):
                source.stream_frozen_source(rows.append, "0" * 64, url=url)
        with (
            patch.object(source, "MAX_LINE", 4),
            patch.object(source.urllib.request, "urlopen", return_value=Response(raw)),
        ):
            with self.assertRaisesRegex(ValueError, "Download exceeds"):
                source.stream_frozen_source(rows.append, sha256(raw).hexdigest(), url=url)

    def test_rejects_redirect_and_unreviewed_metadata(self):
        raw = b"{}\n"
        with patch.object(source.urllib.request, "urlopen", return_value=Response(raw)):
            with self.assertRaisesRegex(ValueError, "Unexpected redirect"):
                source.stream_frozen_source(
                    lambda row: None, sha256(raw).hexdigest(), url="https://example.invalid/other"
                )
        props = {
            "license": source.CC_BY,
            "attributionStatement": "Fixture",
            "statementCode": "A",
            "gradeLevel": '["6","7"]',
            "caseIdentifierUUID": "uuid",
            "caseIdentifierURI": "uri",
            "description": "Add two numbers.",
        }
        node = {
            "license": source.CC_BY,
            "attribution": "Fixture",
            "source_version": "v1",
            "statement_code": "A",
            "grades": "6;7",
            "case_uuid": "uuid",
            "case_uri": "uri",
            "description_sha256": sha256(props["description"].encode()).hexdigest(),
        }
        self.assertEqual(source.verify_node(node, props, source_version="v1"), props["description"])
        for changes in (
            {"license": "restricted"},
            {"attributionStatement": "Other"},
            {"description": "Changed."},
            {"gradeLevel": ["8"]},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                source.verify_node(node, dict(props, **changes), source_version="v1")
