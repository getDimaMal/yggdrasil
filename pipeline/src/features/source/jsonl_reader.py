import hashlib
from decimal import Decimal

from core.file import FileService

from .source_models import SourceRecord


class JsonlReader:
    def __init__(self, stream, *, expected_sha256, max_bytes, max_line):
        self._stream = stream
        self._expected_sha256 = expected_sha256
        self._max_bytes = max_bytes
        self._max_line = max_line
        self.completed = False

    def records(self):
        digest = hashlib.sha256()
        size = 0
        number = 0
        while line := self._stream.readline(self._max_line + 1):
            number += 1
            size += len(line)
            if size > self._max_bytes or len(line) > self._max_line:
                raise ValueError("source_read_limit")
            digest.update(line)
            try:
                value = FileService.parse_json(line, parse_float=Decimal)
            except (ValueError, RecursionError, ArithmeticError) as error:
                raise ValueError(f"invalid_jsonl_record:{number}") from error
            if not isinstance(value, dict):
                raise ValueError(f"invalid_jsonl_record:{number}")
            yield SourceRecord(number, value)

        if not size:
            raise ValueError("empty_source_file")
        if digest.hexdigest() != self._expected_sha256:
            raise ValueError("source_digest_mismatch")
        self.completed = True
