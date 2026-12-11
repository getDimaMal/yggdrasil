"""Historical read-only reconstruction and local rehearsal CLI."""
import json
from auditor.tests.support.experiment import reconstruct
from auditor.models.integrity import digest, encode
from auditor.models.integrity import require

def main(*, groq_pilot=False, verify_frozen=False, verify_reservation=False, verify_claim=False, verify_transport=False, verify_publication=False):
    require(not verify_publication or verify_claim, "arguments")
    require(not verify_transport or verify_claim, "arguments")
    require(not verify_claim or verify_frozen, "arguments")
    require(not verify_reservation or verify_frozen, "arguments")
    require(not verify_frozen or groq_pilot, "arguments")
    report,new_prepared=reconstruct(groq_pilot=groq_pilot)
    if verify_frozen:
        from auditor.tests.support.experiment import verify_reconstruction
        from auditor.tests.support.experiment import candidate_plan
        verify_reconstruction(report)
        candidate = candidate_plan(new_prepared, activation_id="offline-check", approval_ref="not-authorized",
            revision="d6adace5243ed16cec6f4369b919749ca0a88a036ea01b2b55e05ea6ce0d1860",
            expires_at="2000-01-01T00:00:00+00:00", rights_ref="not-authorized")
        report.update(frozen_match=True, candidate_plan_sha256=digest(encode(candidate)))
    if verify_reservation:
        from auditor.tests.support.academic_reservation import verify_local_reservation
        report["reservation_rehearsal"] = verify_local_reservation(new_prepared, revision=candidate["revision"])
    if verify_claim:
        from auditor.tests.support.academic_reservation import verify_local_claim
        report["publication_rehearsal" if verify_publication else "transport_rehearsal" if verify_transport else "claim_rehearsal"] = verify_local_claim(
            new_prepared, revision=candidate["revision"], transport=verify_transport, publication=verify_publication)
    print(json.dumps(report,sort_keys=True))

if __name__=="__main__":
    try:
        import sys
        require(sys.argv[1:] in ([],["--groq-pilot"],["--verify-frozen-groq"],["--verify-frozen-reservation"],["--verify-frozen-claim"],["--verify-frozen-transport"],["--verify-frozen-publication"]),"arguments")
        main(groq_pilot=bool(sys.argv[1:]), verify_frozen=sys.argv[1:] in (["--verify-frozen-groq"],["--verify-frozen-reservation"],["--verify-frozen-claim"],["--verify-frozen-transport"],["--verify-frozen-publication"]),
             verify_reservation=sys.argv[1:]==["--verify-frozen-reservation"],
             verify_claim=sys.argv[1:] in (["--verify-frozen-claim"],["--verify-frozen-transport"],["--verify-frozen-publication"]),
             verify_transport=sys.argv[1:]==["--verify-frozen-transport"],
             verify_publication=sys.argv[1:]==["--verify-frozen-publication"])
    except Exception:
        raise SystemExit("historical_reconstruction_failed") from None
