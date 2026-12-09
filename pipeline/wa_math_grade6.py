"""Extract factual metadata from the pinned OSPI mathematics workbook.

Do not redistribute statements, translations, or the raw workbook before
document-specific rights review. A domain label is not a graph parent ID.
"""
import argparse
import csv
import hashlib
import io
import json
import re
import urllib.request
import zipfile
from pathlib import Path

from openpyxl import load_workbook

SOURCE_ID = "US-WA-OSPI-MATH-2026"
URL = "https://ospi.k12.wa.us/sites/default/files/2026-08/math26-final-adoption-spreadsheet.xlsx"
SHA256 = "f64c3f826a34128245b9761ba6d2daad766314944ec9daab2a2727a260cc7f76"
SHEET = "K-8 and Connections"
EXPECTED_COUNT = 33
LIMIT = 32 * 1024 * 1024
FIELDS = ("id", "source_id", "source_version", "source_sha256", "source_url",
          "source_sheet", "source_row", "external_id", "country", "region",
          "discipline", "grade", "domain", "statement_sha256", "node_type",
          "level")
HEADERS = {0: "Full Code", 1: "Grade Level", 2: "Domain",
           3: "2026 Mathematics Standard"}
GRADE6 = re.compile(r"^(?:grade\s*0?6|0?6|sixth grade)$", re.I)
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._:/()\-]{0,119}")


def download():
    req = urllib.request.Request(URL, headers={"User-Agent": "Yggdrasil-grade6/0.1"})
    with urllib.request.urlopen(req, timeout=45) as response:
        if response.geturl() != URL:
            raise ValueError("Unexpected source redirect")
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT or hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Source version changed or download invalid")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(info.file_size for info in archive.infolist()) > 128 * 1024 * 1024:
            raise ValueError("Workbook expands beyond limit")
    return data


def clean(value):
    return str(value).strip() if value is not None else ""


def extract(rows, expected_count):
    """Rows include workbook headers. No statement text is returned."""
    records = []
    seen = set()
    header_checked = False
    for number, row in enumerate(rows, 1):
        if number <= 2:
            continue
        if number == 3:
            if any(i >= len(row) or clean(row[i]) != expected
                   for i, expected in HEADERS.items()):
                raise ValueError("Workbook header changed")
            header_checked = True
            continue
        if len(row) < 2 or not GRADE6.fullmatch(clean(row[1])):
            continue
        if len(row) < 4:
            raise ValueError(f"Missing fields at row {number}")
        code, _, domain, statement = map(clean, row[:4])
        if (not CODE.fullmatch(code) or not domain or len(domain) > 100
                or not domain[0].isalnum() or "\n" in domain or not statement):
            raise ValueError(f"Invalid Grade 6 fields at row {number}")
        if code in seen:
            raise ValueError(f"Duplicate code at row {number}")
        seen.add(code)
        records.append(dict(
            id=f"{SOURCE_ID}:{code}", source_id=SOURCE_ID, source_version="2026",
            source_sha256=SHA256, source_url=URL, source_sheet=SHEET,
            source_row=number, external_id=code, country="US", region="US-WA",
            discipline="Mathematics", grade=6, domain=domain,
            statement_sha256=hashlib.sha256(statement.encode("utf-8")).hexdigest(),
            node_type="educational_requirement", level="Foundation"))
    if not header_checked or not records or len(records) != expected_count:
        raise ValueError(f"Unexpected Grade 6 count: {len(records)}")
    return sorted(records, key=lambda r: r["external_id"])


def serialize(records):
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(records)
    csv_text = buffer.getvalue()
    json_text = json.dumps(records, ensure_ascii=False, indent=2) + "\n"
    # Verify both formats represent the same data, allowing CSV string types.
    if list(csv.DictReader(io.StringIO(csv_text))) != [
            {k: str(v) for k, v in r.items()} for r in records]:
        raise ValueError("CSV round-trip mismatch")
    if json.loads(json_text) != records:
        raise ValueError("JSON round-trip mismatch")
    return {"standards.csv": csv_text, "standards.json": json_text}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = download()
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        sheet = wb[SHEET]
        if (sheet.max_row or 0) > 20000 or (sheet.max_column or 0) > 200:
            raise ValueError("Worksheet dimensions exceed limits")
        records = extract(sheet.iter_rows(values_only=True), EXPECTED_COUNT)
        if records != extract(sheet.iter_rows(values_only=True), EXPECTED_COUNT):
            raise ValueError("Repeated extraction differs")
    finally:
        wb.close()
    files = serialize(records)
    if files != serialize(records):
        raise ValueError("Repeated serialization differs")
    report = {
        "status": "passed", "source_id": SOURCE_ID, "source_url": URL,
        "publisher": "Washington Office of Superintendent of Public Instruction",
        "source_sha256": SHA256, "source_sheet": SHEET, "grade": 6,
        "expected_count": EXPECTED_COUNT, "record_count": len(records),
        "unique_external_ids": len({r["external_id"] for r in records}),
        "domain_count": len({r["domain"] for r in records}),
        "statement_text_exported": False,
        "hierarchy": "domain grouping only; parent IDs not inferred",
        "license_notice": "Metadata-only pending document-specific redistribution review",
        "checks": ["pinned source", "headers", "required fields", "record count",
                   "unique codes", "repeat extraction", "repeat serialization",
                   "CSV and JSON round-trip"],
        "file_sha256": {name: hashlib.sha256(value.encode("utf-8")).hexdigest()
                        for name, value in files.items()},
    }
    args.output.mkdir(parents=True, exist_ok=True)
    files["validation.json"] = json.dumps(report, indent=2) + "\n"
    for name, value in files.items():
        (args.output / name).write_bytes(value.encode("utf-8"))
    print(files["validation.json"])


if __name__ == "__main__":
    main()
