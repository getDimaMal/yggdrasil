"""Synthetic execution fixtures; never a production execution entry point."""
from auditor.models.contracts import FAILURES, ValidationError
from auditor.models.wire import failure
from auditor.protocols.wa_va_multi_agent_v1 import normalize
from auditor.tests.support.deployment import validate_gate
from auditor.storages.ledger import Ledger

def simulate_batch(*, plan, prepared, journal_snapshot, reservation_commit,
                   activation_sha, event, ledger_path, mock_transport):
    """Run synthetic fixtures only; never retry or continue after uncertainty.

    The injected callback must be an offline fixture. No live adapter is
    supplied. The exclusive local ledger prevents re-entry on this path;
    production cross-run exactly-once launch is NOT established here.
    """
    binding = validate_gate(plan, prepared, journal_snapshot, reservation_commit,
                            activation_sha, event)
    return _simulate_claimed(plan, prepared, binding, ledger_path, mock_transport)

def _simulate_claimed(plan, prepared, binding, ledger_path, mock_transport):
    """Internal offline fixture executor; no public claim receipt entry point."""
    ledger = Ledger(ledger_path, plan, initialize=True)
    records = []
    for p in prepared:
        h = ledger.reserve(p)
        try:
            raw = mock_transport(p)
        except ValidationError as exc:
            code = str(exc)
            r = failure(p, code if code in FAILURES - {"not_run"} else "transport_unknown_outcome")
        except Exception:
            r = failure(p, "transport_unknown_outcome")
        else:
            try:
                r = normalize(p, raw)
            except ValidationError as exc:
                code = str(exc)
                r = failure(p, code if code in FAILURES else "invalid_response")
        usage = r.get("usage")
        counts = {k:usage[k] for k in ("prompt_tokens","completion_tokens","total_tokens")} if usage else None
        ledger.finish(h, status=r["status"], usage=counts,
                      response_sha256=r.get("response_sha256"))
        records.append(r)
        receipt = next(x["receipt"] for x in ledger.snapshot() if x["request_sha256"] == h)
        if r["status"] != "provisional" or receipt["reservation_exceeded"]:
            break
    attempted = {r["identity"]["request_sha256"] for r in records}
    records.extend(failure(p,"not_run") for p in prepared
                   if p.identity["request_sha256"] not in attempted)
    return {"mode":"offline_mock", "binding":binding, "records":records,
            "ledger":ledger.snapshot(), "canonical_changes":0}
