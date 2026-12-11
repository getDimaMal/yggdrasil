"""Synthetic transport and deterministic fake-curl rehearsals."""
from datetime import datetime, timezone
import json
import subprocess
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
import time

from auditor.tests.support.experiment import historical_validators, prepare_synthetic
from auditor.models.integrity import encode
from auditor.tests.support.experiment import make_plan
from auditor.models.integrity import require, utc, positive
from auditor.tests.support.experiment import exact_plan, _run_batch
from auditor.adapters.transport import _bounded_post
from auditor.tests.support.responses import envelope
from auditor.tests.support.catalog import historical_catalog

def _curl_once(prepared, key, *, run):
    """One bounded POST; never returns raw error text or logs the key.

    No environment lookup or default runner. The trusted caller must
    independently authorize the actual execution context; a test fixture
    callback is not that authority.
    """
    require(prepared.validator == historical_validators().get(prepared.validator.id)
            and prepared == prepare_synthetic(prepared.validator.id),
            "transport_synthetic_only")
    with historical_catalog():
        return _bounded_post(prepared,key,run=run,approved_validator=historical_validators()[prepared.validator.id])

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
        require(all(p==prepare_synthetic(p.validator.id) for p in prepared),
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
            provider=prepared.validator.provider.id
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

def rehearse_transport(plan,prepared,binding,ledger_path,*,fault=None):
    """Hardcoded fake curl subprocess, no external callbacks or network."""
    require(fault in (None,"unavailable","unknown","invalid_response","overrun","short_wait"),
            "academic_fixture_fault")
    prepared=tuple(prepared)
    exact_plan(plan,prepared)
    calls=[]
    waits=[]
    simulated=[0.0]
    def sleep(seconds):
        waits.append(seconds)
        simulated[0]+=seconds if fault!="short_wait" else seconds-1
    def fixture(args,**kw):
        if "--version" in args:
            return SimpleNamespace(returncode=0,stdout=b"curl 8.4.0")
        raw=Path(args[args.index("--data-binary")+1][1:]).read_bytes()
        p=next(p for p in prepared if p.body==raw and p.validator.provider.endpoint==args[-1])
        require(args[-1]==historical_validators()[p.validator.id].provider.endpoint,
                "academic_fixture_endpoint")
        calls.append(p.identity["request_sha256"])
        simulated[0]+=2
        if fault=="unavailable":
            return SimpleNamespace(returncode=0,stdout=b"429")
        if fault=="unknown":
            return SimpleNamespace(returncode=28,stdout=b"")
        out=Path(args[args.index("--output")+1])
        n=100000 if fault=="overrun" else 10
        decision={"relation":"equivalent","grade_comparison":"same_or_overlapping",
                  "rationale":"OFFLINE FIXTURE ONLY; not a scientific conclusion.",
                  "wa_components":["fixture"],"va_components":["fixture"],
                  "evidence_ids":list(p.primary_ids)}
        out.write_bytes(b"invalid" if fault=="invalid_response" else encode({
            "model":p.validator.model.name,"choices":[{"finish_reason":"stop",
            "message":{"content":json.dumps(decision)}}],
            "usage":{"prompt_tokens":n,"completion_tokens":20,"total_tokens":n+20}}))
        return SimpleNamespace(returncode=0,stdout=b"200")
    with historical_catalog():
        result=_run_batch(plan,prepared,binding,ledger_path,
            post=lambda p:_bounded_post(p,"fixture-only-not-a-real-key",run=fixture,approved_validator=historical_validators()[p.validator.id]),
            clock=lambda:simulated[0],sleep=sleep)
    return result,{"fixture_calls":len(calls),"waits":waits,"simulated_elapsed_seconds":simulated[0],
                   "provider_calls":0,"execution_authorized":False}


class CurlFixture:
    def __init__(self,p,*,status=b"200",returncode=0,body=None,version=b"curl 8.4.0",timeout=False):
        self.p=p
        self.status=status
        self.returncode=returncode
        self.body=encode(envelope(p)) if body is None else body
        self.version=version
        self.timeout=timeout
        self.calls=[]
    def __call__(self,args,**kw):
        if "--version" in args:
            return SimpleNamespace(returncode=0,stdout=self.version)
        self.calls.append((args,kw))
        if self.timeout:
            raise subprocess.TimeoutExpired(args,1)
        request=Path(args[args.index("--data-binary")+1][1:])
        self.request=request.read_bytes()
        self.request_mode=request.stat().st_mode & 0o777
        self.response=Path(args[args.index("--output")+1])
        self.response.write_bytes(self.body)
        return SimpleNamespace(returncode=self.returncode,stdout=self.status)
