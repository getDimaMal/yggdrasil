"""Pinned evidence reading and historical approval reconstruction."""
import json
from auditor.models.integrity import digest, require


def read_historical_evidence(*, experiment, manifest):
    """Verify original evidence bytes before the external historical decoder."""
    evidence = experiment.profile.historical
    require(evidence is not None, "historical_evidence_required")
    objects = manifest["evidence_objects"]
    pins = {o["path"]: o["git_blob_sha256"] for o in objects}
    require(len(pins) == len(objects), "research_evidence_duplicate")
    records = []
    for raw, path, expected in (
        (evidence.history_bytes, evidence.history_path, evidence.history_blob),
        (evidence.comparison_bytes, evidence.comparison_path, evidence.comparison_blob),
        (evidence.assessment_bytes, evidence.assessment_path, evidence.assessment_blob),
    ):
        actual = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
        require(actual == expected == pins.get(path), "research_blob:" + path)
        records.append(json.loads(raw))
    return tuple(records)


def reconstruct_historical_approval_plan(record, *, experiment, now):
    """Reconstruct archived plan metadata only, never grant execution.

    Validate the decoded fields at the explicitly supplied historical time,
    but bind the plan to the unmodified archived approval representation.
    """
    from auditor.config.loaders import decode_historical_owner_approval
    from auditor.services.authorization import plan_from_approval
    decoded, original_hash = decode_historical_owner_approval(record)
    plan = plan_from_approval(decoded, identity=experiment.profile.historical.identity,
                              experiment=experiment, now=now)
    return dict(plan, approval_ref="owner-approval-" + original_hash)
