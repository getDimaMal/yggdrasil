"""Shared deterministic source pins, file checks and metadata serialization."""
import csv
import hashlib
import io
import json

RELEASE = "v1.17.0"
URL = f"https://cdn.learningcommons.org/knowledge-graph/{RELEASE}/exports/nodes.jsonl?ref=docs_curl"
MAX_LINE = 2 * 1024 * 1024
CC_BY = "https://creativecommons.org/licenses/by/4.0/"

CASE_EXPORT_SHA = "e639a662bb07a209fc730b7fb199abb5b70d36b02b445b7b0df672b4f14e88d5"

def read_verified(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Unexpected input digest: {path.name}")
    return json.loads(data)

def serialize_table(name, records, fields):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(records)
    csv_text = buf.getvalue()
    json_text = json.dumps(records, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if list(csv.DictReader(io.StringIO(csv_text))) != [
            {key: str(value) for key, value in row.items()} for row in records]:
        raise ValueError(f"{name}: CSV round-trip mismatch")
    if json.loads(json_text) != records:
        raise ValueError(f"{name}: JSON round-trip mismatch")
    return {name + ".csv": csv_text, name + ".json": json_text}
