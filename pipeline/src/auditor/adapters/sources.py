"""Temporary bounded source reader/verifier; version and URL are explicit."""
from auditor.models.integrity import digest, require


def stream_frozen_source(consume, sha, *, url):
    from sources import stream
    return stream(url, consume, 512*1024*1024, sha)


def verify_node(node,props,*,source_version):
    from sources import rights, grades, strval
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
