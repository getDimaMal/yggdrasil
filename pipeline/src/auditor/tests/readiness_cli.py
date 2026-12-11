"""Explicit current-profile reconstruction and local rehearsal CLI."""
import json
from auditor.models.integrity import digest, encode
from auditor.models.integrity import require

def verify_profile(profile_path, expected_blob):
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
    from auditor.tests.rehearsal import verify_profile_rehearsal
    rehearsal=verify_profile_rehearsal(experiment,prepared,deployment=DEPLOYMENT)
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
        require(len(sys.argv) == 4 and sys.argv[1] == "--verify-profile", "arguments")
        verify_profile(sys.argv[2], sys.argv[3])
    except Exception:
        raise SystemExit("profile_reconstruction_failed") from None
