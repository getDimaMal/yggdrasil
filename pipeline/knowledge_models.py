"""Shared metadata-only representation and deterministic serialization."""
import csv
import io
import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Standard:
    id: str
    source_id: str
    source_version: str
    source_sha256: str
    source_url: str
    source_sheet: str
    source_row: int
    external_id: str
    country: str
    region: str
    discipline: str
    education_stage: str
    grade_or_course: str
    domain: str
    statement_sha256: str
    node_type: str = "educational_requirement"
    level: str = "Foundation"

    def record(self):
        return asdict(self)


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
