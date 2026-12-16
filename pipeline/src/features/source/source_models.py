from collections.abc import Iterator
from dataclasses import dataclass

from core.data_contract import SourceFile, SourceVersion


@dataclass(frozen=True)
class SourceRecord:
    line_number: int
    value: dict


@dataclass(frozen=True)
class SourceRead:
    version: SourceVersion
    file: SourceFile
    records: Iterator[SourceRecord]
