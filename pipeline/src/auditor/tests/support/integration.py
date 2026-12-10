"""Complete local simulation; no network transport or API credentials.

The fixture subprocess is implemented here, not supplied by the caller.
This entrypoint never passes subprocess.run to TransportSession and never
writes results to either real GitHub journal. It does not authorize a pilot.
"""
from pathlib import Path
from types import SimpleNamespace
import json

from auditor.models.integrity import encode
from auditor.protocols.wa_va_multi_agent_v1 import prepare_synthetic
from auditor.tests.support.controller import run_local_mock
from auditor.storages.store import GitReservationStore
from auditor.tests.support.deployment import pilot_store
from auditor.models.integrity import require
from auditor.tests.support.transport import TransportSession

def simulate_full_batch(*, store, plan, prepared, reservation_commit,
                        activation_sha, event, ledger_path, minute_limits,
                        fault=None):
    """Consume claim, run hardcoded transport fixture, atomically finalize."""
    require(type(store) is GitReservationStore and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir() and not store.read_only,"local_mock_only")
    require(fault in (None,"unavailable","invalid_response","overrun"),"mock_fault")
    prepared=tuple(prepared)
    require(all(p==prepare_synthetic(p.validator.id) for p in prepared),
            "transport_synthetic_only")
    keys={p.validator.provider.endpoint for p in prepared}
    requests=[]
    def fixture(args,**kw):
        if "--version" in args:
            return SimpleNamespace(returncode=0,stdout=b"curl 8.4.0")
        require(args[-1] in keys,"mock_endpoint")
        raw=Path(args[args.index("--data-binary")+1][1:]).read_bytes()
        p=next(p for p in prepared if p.body==raw and p.validator.provider.endpoint==args[-1])
        requests.append(p.validator.id)
        path=Path(args[args.index("--output")+1])
        if fault=="unavailable":
            return SimpleNamespace(returncode=0,stdout=b"429")
        if fault=="invalid_response":
            path.write_bytes(b"not JSON")
        else:
            n=100000 if fault=="overrun" else 10
            response={"model":p.validator.model.name,"choices":[{"finish_reason":"stop",
                "message":{"content":json.dumps({"relation":"equivalent",
                    "grade_comparison":"same_or_overlapping","rationale":"Both require addition.",
                    "wa_components":["addition"],"va_components":["addition"],
                    "evidence_ids":["A","B"]})}}],
                "usage":{"prompt_tokens":n,"completion_tokens":20,"total_tokens":n+20,
                    **({"cost":0} if p.validator.provider.id=="openrouter" else {})}}
            path.write_bytes(encode(response))
        return SimpleNamespace(returncode=0,stdout=b"200")
    session=TransportSession(plan,prepared,minute_limits=minute_limits,run=fixture)
    result=run_local_mock(store=store,plan=plan,prepared=prepared,
        reservation_commit=reservation_commit,activation_sha=activation_sha,
        event=event,ledger_path=ledger_path,
        mock_transport=lambda p:session.send(p,"fixture-only-not-a-real-key"))
    receipt=store.finalize_mock(result,expected_head=result["binding"]["claim_commit"])
    readback=store.read_result(receipt["bundle_sha256"])
    require(readback["records"]==result["records"],"mock_result_readback")
    return {"mode":"offline_mock","fixture_calls":requests,"inference_calls":0,
        "receipt":receipt,"records":readback["records"],"canonical_changes":0}
