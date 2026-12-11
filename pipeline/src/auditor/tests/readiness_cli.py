"""Historical read-only reconstruction and local rehearsal CLI."""
import json
from auditor.tests.fixtures import reconstruct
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
        from auditor.tests.fixtures import verify_reconstruction
        from auditor.tests.fixtures import candidate_plan
        verify_reconstruction(report)
        candidate = candidate_plan(new_prepared, activation_id="offline-check", approval_ref="not-authorized",
            revision="d6adace5243ed16cec6f4369b919749ca0a88a036ea01b2b55e05ea6ce0d1860",
            expires_at="2000-01-01T00:00:00+00:00", rights_ref="not-authorized")
        report.update(frozen_match=True, candidate_plan_sha256=digest(encode(candidate)))
    if verify_reservation:
        from auditor.tests.rehearsal import verify_local_reservation
        report["reservation_rehearsal"] = verify_local_reservation(new_prepared, revision=candidate["revision"])
    if verify_claim:
        from auditor.tests.rehearsal import verify_local_claim
        report["publication_rehearsal" if verify_publication else "transport_rehearsal" if verify_transport else "claim_rehearsal"] = verify_local_claim(
            new_prepared, revision=candidate["revision"], transport=verify_transport, publication=verify_publication)
    print(json.dumps(report,sort_keys=True))

def verify_prospective(profile_path, expected_blob):
    """Reconstruct source and exercise the isolated fake-transport lifecycle."""
    from auditor import compose_experiment
    from auditor.protocols import academic_alignment
    from validate_research import ROOT
    from auditor.adapters.sources import stream_frozen_source, verify_node
    from auditor.services.planning import candidate_plan
    experiment = compose_experiment(profile_path=profile_path, expected_blob=expected_blob,
                                    repository_root=ROOT, method=academic_alignment)
    require(experiment.profile.historical is None, "prospective_profile_required")
    report, prepared = experiment.reconstruct(stream_frozen_source, verify_node)
    plan = candidate_plan(prepared, experiment=experiment,
        activation_id="offline-check", approval_ref="not-authorized",
        revision="0"*64, expires_at="2000-01-01T00:00:00+00:00", rights_ref="not-authorized")
    from auditor.tests.fixtures import DEPLOYMENT
    from auditor.tests.rehearsal import verify_prospective_rehearsal
    rehearsal=verify_prospective_rehearsal(experiment,prepared,deployment=DEPLOYMENT)
    print(json.dumps({"experiment_id": experiment.profile.experiment_id,
        "offline_rehearsal": rehearsal,
        "verified_descriptors": report["descriptor_count"], "request_hashes_verified": len(prepared),
        "reserved_tokens": experiment.profile.policy.reserved_tokens,
        "candidate_plan_sha256": digest(encode(plan)), "provider_calls": 0,
        "production_journal_writes": 0, "canonical_changes": 0, "execution_authorized": False},
        sort_keys=True))


if __name__=="__main__":
    try:
        import sys
        if len(sys.argv) == 4 and sys.argv[1] == "--verify-prospective":
            verify_prospective(sys.argv[2], sys.argv[3])
            raise SystemExit(0)
        require(sys.argv[1:] in ([],["--groq-pilot"],["--verify-frozen-groq"],["--verify-frozen-reservation"],["--verify-frozen-claim"],["--verify-frozen-transport"],["--verify-frozen-publication"]),"arguments")
        main(groq_pilot=bool(sys.argv[1:]), verify_frozen=sys.argv[1:] in (["--verify-frozen-groq"],["--verify-frozen-reservation"],["--verify-frozen-claim"],["--verify-frozen-transport"],["--verify-frozen-publication"]),
             verify_reservation=sys.argv[1:]==["--verify-frozen-reservation"],
             verify_claim=sys.argv[1:] in (["--verify-frozen-claim"],["--verify-frozen-transport"],["--verify-frozen-publication"]),
             verify_transport=sys.argv[1:]==["--verify-frozen-transport"],
             verify_publication=sys.argv[1:]==["--verify-frozen-publication"])
    except Exception:
        raise SystemExit("historical_reconstruction_failed") from None
