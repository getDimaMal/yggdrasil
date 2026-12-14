"""
Bounded HTTP transport. The trusted caller validates scope and authorization.

Keys are passed privately through stdin; no retries, redirects or raw logs.
"""

import os
import re
import subprocess
import tempfile
from pathlib import Path

from auditor.auditor_utils import ValidationError, require
from auditor.models.catalog import parse_catalog
from auditor.models.experiment import ExecutionPolicy
from auditor.models.infrastructure import (
    CURL_VERSION_TIMEOUT_SECONDS,
    PROCESS_EXIT_GRACE_SECONDS,
    TransportPolicy,
)
from auditor.models.wire import REQUEST_LIMIT, RESPONSE_LIMIT

CURL = "/usr/bin/curl"
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C"}
KEY_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,512}")


class TransportHTTPError(ValidationError):
    """Fixed diagnostic plus numeric HTTP status; never stores response body."""

    def __init__(self, status):
        require(
            type(status) is int and 100 <= status <= 599 and status != 200, "transport_http_status"
        )
        super().__init__("unavailable" if status == 429 or status >= 500 else "http_error")
        self.http_status = status


def _private_write(path, raw):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(raw)


def _call(run, args, *, input_bytes=b"", timeout):
    try:
        return run(
            args,
            input=input_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=dict(ENV),
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValidationError("transport_unknown_outcome") from None


class ExecutionTransportAdapter:
    """Bounded HTTP transport using an explicitly supplied process runner."""

    def __init__(self, run):
        self._run = run

    def check_version(self):
        p = _call(self._run, [CURL, "--disable", "--version"], timeout=CURL_VERSION_TIMEOUT_SECONDS)
        m = re.match(rb"curl (\d+)\.(\d+)\.(\d+)\b", p.stdout or b"")
        require(
            p.returncode == 0 and m is not None and tuple(map(int, m.groups())) >= (8, 4, 0),
            "curl_version",
        )
        # 8.4+ limits unknown-length downloads too. No automatic decompression.

    def post(self, prepared, key, *, approved_validator, transport, policy):
        """Internal wire primitive; caller must validate scope and authorization."""
        require(type(transport) is TransportPolicy, "runtime_transport_policy")
        require(type(policy) is ExecutionPolicy, "profile_size_limits")
        require(prepared.validator == approved_validator, "transport_provider")
        provider = approved_validator.provider
        parse_catalog(
            {
                provider.id: {
                    "endpoint": provider.endpoint,
                    "credential_ref": provider.credential_ref,
                    "wire_protocol": provider.wire_protocol,
                }
            },
            {},
        )
        require(
            prepared.validator.model.provider_id == prepared.validator.provider.id,
            "transport_provider",
        )
        require(isinstance(key, str) and KEY_PATTERN.fullmatch(key), "transport_key")
        require(
            0 < len(prepared.body) <= min(REQUEST_LIMIT, policy.max_request_bytes), "request_size"
        )
        self.check_version()
        with tempfile.TemporaryDirectory(prefix="ygg-auditor-") as directory:
            root = Path(directory)
            request = root / "request.json"
            response = root / "response.json"
            _private_write(request, prepared.body)
            _private_write(response, b"")
            # The key travels in stdin config, never argv or child environment.
            # It cannot inject extra curl options due to the strict character set.
            config = ('header = "Authorization: Bearer ' + key + '"\n').encode("ascii")
            args = [
                CURL,
                "--disable",
                "--config",
                "-",
                "--silent",
                "--no-location",
                "--globoff",
                "--retry",
                "0",
                "--noproxy",
                "*",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "--tlsv1.2",
                "--http1.1",
                "--connect-timeout",
                str(transport.connect_timeout_seconds),
                "--max-time",
                str(transport.request_timeout_seconds),
                "--max-filesize",
                str(min(RESPONSE_LIMIT, policy.max_response_bytes)),
                "--request",
                "POST",
                "--header",
                "Content-Type: application/json",
                "--header",
                "Accept: application/json",
                "--header",
                "Accept-Encoding: identity",
                "--data-binary",
                "@" + str(request),
                "--output",
                str(response),
                "--write-out",
                "%{http_code}",
                prepared.validator.provider.endpoint,
            ]
            p = _call(
                self._run,
                args,
                input_bytes=config,
                timeout=transport.request_timeout_seconds + PROCESS_EXIT_GRACE_SECONDS,
            )
            if p.returncode == 63:
                raise ValidationError("response_size")
            require(p.returncode == 0, "transport_unknown_outcome")
            require(
                isinstance(p.stdout, bytes) and re.fullmatch(rb"[1-5][0-9]{2}", p.stdout),
                "transport_unknown_outcome",
            )
            status = int(p.stdout)
            if status != 200:
                raise TransportHTTPError(status)
            require(
                response.is_file()
                and response.stat().st_size <= min(RESPONSE_LIMIT, policy.max_response_bytes),
                "response_size",
            )
            raw = response.read_bytes()
            require(
                0 < len(raw) <= min(RESPONSE_LIMIT, policy.max_response_bytes), "invalid_response"
            )
            return raw
