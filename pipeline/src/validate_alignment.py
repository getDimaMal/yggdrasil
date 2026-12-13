"""Offline validation of a pinned academic alignment experiment candidate.

No source acquisition, provider requests, Git journal access or authorization.
"""
import argparse
import json
from pathlib import Path

from auditor.controllers.composition import compose_active_experiment
from auditor.models.context import ExecutionTrust
from auditor.models.integrity import require
from auditor.protocols import academic_alignment
from auditor.services.owner import compose_journal


def validate(profile_path, *, repository_root, deployment, reviewed_revision):
    root = Path(repository_root).resolve()
    experiment, context = compose_active_experiment(repository_root=root,
        deployment=deployment, reviewed_revision=reviewed_revision, method=academic_alignment)
    require(profile_path == context.journal.experiment_directory + "/profile.json",
            "profile_active_directory")
    store = compose_journal(
        configuration=context.journal, experiment=experiment, context=context)
    require((root / context.identity.workflow_path).is_file(), "candidate_workflow")
    require(not (root / context.identity.activation_path).exists(), "candidate_activation")
    plan = experiment.validate_plan()
    return {
        "experiment_id": experiment.profile.experiment_id,
        "profile_blob": deployment.profile_blob,
        "infrastructure_sha256": deployment.infrastructure_sha256,
        "revision": reviewed_revision,
        "task_count": len(experiment.tasks()),
        "descriptor_count": plan["descriptor_count"],
        "request_count": len(plan["requests"]),
        "reserved_tokens": experiment.profile.policy.reserved_tokens,
        "paid_budget": experiment.profile.policy.paid_budget,
        "workflow_id": context.identity.workflow_id,
        "journal_genesis": store.genesis,
        "provider_calls": 0,
        "production_journal_writes": 0,
        "canonical_changes": 0,
        "execution_authorized": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--profile-blob", required=True)
    parser.add_argument("--infrastructure", type=Path, required=True)
    parser.add_argument("--infrastructure-sha256", required=True)
    parser.add_argument("--credential-ref", required=True)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    trust = ExecutionTrust(
        (root / args.infrastructure).resolve(), args.infrastructure_sha256,
        args.profile_blob, args.credential_ref)
    report = validate(args.profile, repository_root=root, deployment=trust,
                      reviewed_revision=args.revision)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
