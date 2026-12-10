"""Bounded curl transport for synthetic tests and the gated academic pilot.

The synthetic entry point regenerates its fixture request. The private
wire primitive is also used by auditor.academic_runner only after exact
plan, owner approval and durable claim verification. This module itself
neither grants execution authority nor verifies actual provider quotas.
"""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import subprocess
import tempfile
from threading import Lock
import time

from auditor.adapters import (ALL_PROVIDERS, REQUEST_LIMIT, RESPONSE_LIMIT,
                             ValidationError, encode, prepare_synthetic)
from auditor.ledger import make_plan, require, utc, positive

CURL = "/usr/bin/curl"
CONNECT_SECONDS = 10
TOTAL_SECONDS = 60
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C"}
KEY_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,512}")

class TransportHTTPError(ValidationError):
    """Fixed diagnostic plus numeric HTTP status; never stores response body."""
    def __init__(self, status):
        require(type(status) is int and 100 <= status <= 599 and status != 200,
                "transport_http_status")
        super().__init__("unavailable" if status == 429 or status >= 500 else "http_error")
        self.http_status = status

def _private_write(path, raw):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(raw)

def _call(run, args, *, input_bytes=b"", timeout):
    try:
        return run(args, input=input_bytes, stdout=subprocess.PIPE,
                   stderr=subprocess.DEVNULL, env=dict(ENV), check=False,
                   timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        raise ValidationError("transport_unknown_outcome") from None

def _curl_version(run):
    p = _call(run,[CURL,"--disable","--version"],timeout=5)
    m = re.match(rb"curl (\d+)\.(\d+)\.(\d+)\b",p.stdout or b"")
    require(p.returncode == 0 and m is not None
            and tuple(map(int,m.groups())) >= (8,4,0), "curl_version")
    # 8.4+ limits unknown-length downloads too. No automatic decompression.

def _curl_once(prepared, key, *, run):
    """One bounded POST; never returns raw error text or logs the key.

    No environment lookup or default runner. The trusted caller must
    independently authorize the actual execution context; a test fixture
    callback is not that authority.
    """
    require(prepared.provider == ALL_PROVIDERS.get(prepared.provider.validator_id)
            and prepared == prepare_synthetic(prepared.provider.validator_id),
            "transport_synthetic_only")
    return _bounded_post(prepared,key,run=run)

def _bounded_post(prepared,key,*,run):
    """Internal wire primitive; caller must validate scope and authorization."""
    require(prepared.provider == ALL_PROVIDERS.get(prepared.provider.validator_id),
            "transport_provider")
    require(isinstance(key,str) and KEY_PATTERN.fullmatch(key), "transport_key")
    require(0 < len(prepared.body) <= REQUEST_LIMIT,"request_size")
    _curl_version(run)
    with tempfile.TemporaryDirectory(prefix="ygg-auditor-") as directory:
        root=Path(directory)
        request=root/"request.json"
        response=root/"response.json"
        _private_write(request,prepared.body)
        _private_write(response,b"")
        # The key travels in stdin config, never argv or child environment.
        # It cannot inject extra curl options due to the strict character set.
        config=('header = "Authorization: Bearer '+key+'"\n').encode("ascii")
        args=[CURL,"--disable","--config","-","--silent","--no-location",
              "--retry","0","--noproxy","*","--proto","=https",
              "--proto-redir","=https","--tlsv1.2","--http1.1",
              "--connect-timeout",str(CONNECT_SECONDS),"--max-time",str(TOTAL_SECONDS),
              "--max-filesize",str(RESPONSE_LIMIT),"--request","POST",
              "--header","Content-Type: application/json",
              "--header","Accept: application/json","--header","Accept-Encoding: identity",
              "--data-binary","@"+str(request),"--output",str(response),
              "--write-out","%{http_code}",prepared.provider.endpoint]
        p=_call(run,args,input_bytes=config,timeout=TOTAL_SECONDS+5)
        if p.returncode==63:
            raise ValidationError("response_size")
        require(p.returncode==0,"transport_unknown_outcome")
        require(isinstance(p.stdout,bytes) and re.fullmatch(rb"[1-5][0-9]{2}",p.stdout),
                "transport_unknown_outcome")
        status=int(p.stdout)
        if status!=200:
            raise TransportHTTPError(status)
        require(response.is_file() and response.stat().st_size<=RESPONSE_LIMIT,
                "response_size")
        raw=response.read_bytes()
        require(0<len(raw)<=RESPONSE_LIMIT,"invalid_response")
        return raw

class TransportSession:
    """Per-process conservative rate gate, shared by model IDs on one API.

    Limits are explicitly allocated by a trusted caller, not inferred from
    account quotas. All requests are charged before sending, even on error.
    This is not cross-run/account-wide quota enforcement or authorization.
    No sleep, fallback, retry or automatic budget replenishment.
    """
    def __init__(self, plan, prepared, *, minute_limits, run, clock=time.monotonic):
        expected=make_plan(activation_id=plan["activation_id"],
            approval_ref=plan["approval_ref"],revision=plan["revision"],
            expires_at=plan["expires_at"],prepared=prepared,
            reservations={a["identity"]["request_sha256"]:a["reserved_tokens"]
                          for a in plan["attempts"]},
            provider_budgets=plan["provider_budgets"],rights_ref=plan["rights_ref"],
            paid_budget=plan["paid_budget"])
        require(encode(plan)==encode(expected) and plan["scope"]=="synthetic",
                "transport_synthetic_only")
        require(all(p==prepare_synthetic(p.provider.validator_id) for p in prepared),
                "transport_synthetic_only")
        require(set(minute_limits)==set(plan["provider_budgets"]),"transport_limits")
        for cap in minute_limits.values():
            require(isinstance(cap,dict) and set(cap)=={"requests","tokens"}
                    and all(positive(n) for n in cap.values()),"transport_limits")
        self._limits={k:dict(v) for k,v in minute_limits.items()}
        self._attempts={a["identity"]["request_sha256"]:a["reserved_tokens"]
                        for a in plan["attempts"]}
        self._prepared={p.identity["request_sha256"]:p for p in prepared}
        self._expiry=utc(plan["expires_at"])
        self._history={k:[] for k in self._limits}
        self._seen=set()
        self._run,self._clock=run,clock
        self._lock=Lock()
        self._stopped=False

    def send(self,prepared,key):
        # Serialize an entire request; no concurrent calls on this session.
        with self._lock:
            require(not self._stopped,"transport_stopped")
            require(datetime.now(timezone.utc)<self._expiry,"approval_expired")
            h=prepared.identity["request_sha256"]
            require(h in self._prepared and self._prepared[h]==prepared,
                    "unapproved_request")
            require(h not in self._seen,"attempt_already_reserved")
            provider=prepared.provider.name
            cap=self._limits[provider]
            now=self._clock()
            active=[(t,n) for t,n in self._history[provider] if now-t<60]
            tokens=self._attempts[h]
            require(len(active)+1<=cap["requests"]
                    and sum(n for _,n in active)+tokens<=cap["tokens"],
                    "transport_minute_budget")
            self._seen.add(h)
            self._history[provider]=active+[(now,tokens)]
            try:
                return _curl_once(prepared,key,run=self._run)
            except BaseException:
                self._stopped=True
                raise
