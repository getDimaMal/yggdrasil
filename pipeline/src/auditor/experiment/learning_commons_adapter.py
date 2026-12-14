"""Bounded source acquisition and metadata verification; version and URL are explicit."""

import hashlib
import json
import urllib.request

from auditor.auditor_utils import digest, require

CC_BY = "https://creativecommons.org/licenses/by/4.0/"
MAX_LINE = 2 * 1024 * 1024


def _string_value(p, name):
    val = p.get(name)
    return "" if val is None else str(val)


def _format_grades(p):
    value = p.get("gradeLevel") or []
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, list):
        raise ValueError("Invalid gradeLevel")
    return ";".join(str(x) for x in value)


def _has_reviewed_rights(p):
    return p.get("license") == CC_BY and bool(p.get("attributionStatement"))


class LearningCommonsAdapter:
    def __init__(self, open_source=None):
        self._open_source = urllib.request.urlopen if open_source is None else open_source

    def stream_source(self, consume, sha, *, url):
        hasher = hashlib.sha256()
        size = 0
        req = urllib.request.Request(url, headers={"User-Agent": "Yggdrasil-source-reader"})
        with self._open_source(req, timeout=60) as response:
            if response.geturl() != url:
                raise ValueError("Unexpected redirect")
            while line := response.readline(MAX_LINE + 1):
                size += len(line)
                if size > 512 * 1024 * 1024 or len(line) > MAX_LINE:
                    raise ValueError("Download exceeds configured limits")
                hasher.update(line)
                if line.strip():
                    consume(json.loads(line))
        actual = hasher.hexdigest()
        if actual != sha:
            raise ValueError("Pinned source digest mismatch")
        return {"url": url, "sha256": actual, "size_bytes": size}

    @staticmethod
    def verify_node(node, props, *, source_version):
        require(
            _has_reviewed_rights(props)
            and node["license"] == props["license"]
            and node["attribution"] == props["attributionStatement"]
            and node["source_version"] == source_version
            and node["statement_code"] == _string_value(props, "statementCode")
            and node["grades"] == _format_grades(props)
            and node["case_uuid"] == _string_value(props, "caseIdentifierUUID")
            and node["case_uri"] == _string_value(props, "caseIdentifierURI"),
            "source_metadata",
        )
        text = _string_value(props, "description").strip()
        require(
            (digest(text.encode()) if text else "") == node["description_sha256"],
            "source_description_digest",
        )
        return text
