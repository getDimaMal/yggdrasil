"""Temporary bounded source reader/verifier; version and URL are explicit."""
import hashlib
import json
import urllib.request

from auditor.models.integrity import digest, require

CC_BY = "https://creativecommons.org/licenses/by/4.0/"
MAX_LINE = 2 * 1024 * 1024


def _stream(url, consume, maximum, expected):
    digest = hashlib.sha256()
    size = 0
    req = urllib.request.Request(url, headers={"User-Agent": "Yggdrasil-source-reader"})
    with urllib.request.urlopen(req, timeout=60) as response:
        if response.geturl() != url:
            raise ValueError("Unexpected redirect")
        while line := response.readline(MAX_LINE + 1):
            size += len(line)
            if size > maximum or len(line) > MAX_LINE:
                raise ValueError("Download exceeds configured limits")
            digest.update(line)
            if line.strip():
                consume(json.loads(line))
    sha = digest.hexdigest()
    if sha != expected:
        raise ValueError("Pinned source digest mismatch")
    return {"url": url, "sha256": sha, "size_bytes": size}


def strval(p, name):
    val = p.get(name)
    return "" if val is None else str(val)


def grades(p):
    value = p.get("gradeLevel") or []
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, list):
        raise ValueError("Invalid gradeLevel")
    return ";".join(str(x) for x in value)


def rights(p):
    return p.get("license") == CC_BY and bool(p.get("attributionStatement"))


def stream_frozen_source(consume, sha, *, url):
    return _stream(url, consume, 512*1024*1024, sha)


def verify_node(node,props,*,source_version):
    require(rights(props) and node["license"]==props["license"]
        and node["attribution"]==props["attributionStatement"]
        and node["source_version"]==source_version
        and node["statement_code"]==strval(props,"statementCode")
        and node["grades"]==grades(props)
        and node["case_uuid"]==strval(props,"caseIdentifierUUID")
        and node["case_uri"]==strval(props,"caseIdentifierURI"),"source_metadata")
    text=strval(props,"description").strip()
    require((digest(text.encode()) if text else "")==node["description_sha256"],
            "source_description_digest")
    return text
