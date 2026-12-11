"""Verify the independently pinned historical research in the release snapshot."""
import json
from collections import Counter
from pathlib import Path
from auditor import compose_experiment
from auditor.models.integrity import digest, require
from auditor.protocols import academic_alignment

ROOT = Path(__file__).parents[2]
PROFILE_PATH = "data/reviews/manifests/wa-va-math-multi-agent-v1-profile.json"
PROFILE_BLOB = "ba5ae7e57550db797f6c527785afacdb0d7ce3642f09008f4268e79ecb12fb17"


def historical_experiment():
    """Explicit historical verification target; not a default live experiment."""
    experiment = compose_experiment(profile_path=PROFILE_PATH, expected_blob=PROFILE_BLOB,
                                    repository_root=ROOT, method=academic_alignment)
    require(experiment.profile.historical is not None, "historical_evidence_required")
    return experiment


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


def decode_historical_research(old, comparison, assessment):
    """Interpret the exact historical schema without rewriting the evidence."""
    require(old["schema"] == "wa-va-pilot-snapshot-v1"
            and old["status"] == "frozen_provisional_evidence_not_release"
            and comparison["schema"] == "yggdrasil-ygg046-pilot-comparison-v1"
            and comparison["mode"] == "provisional_comparison_only"
            and assessment["schema"] == "yggdrasil-ygg046-scientific-review-v1"
            and assessment["mode"] == "provisional_scientific_adjudication",
            "research_schema")
    normalized = []
    for row in old["comparisons"]:
        require("baseline_relation" not in row and "baseline_grade" not in row,
                "research_schema")
        item = dict(row)
        item["baseline_relation"] = item.pop("groq_relation")
        item["baseline_grade"] = item.pop("groq_grade")
        normalized.append(item)
    return dict(old, comparisons=normalized), comparison, assessment


def verify_historical_research(*, experiment, manifest, task_id):
    """Verify the archived academic comparison and adjudication contract offline."""
    from validate_manifest import HEX, blob_sha, digest, require, sha
    profile = experiment.profile
    require(profile.historical is not None, "historical_evidence_required")

    def unique(rows, key, code):
        require(isinstance(rows, list), code)
        result = {r[key]: r for r in rows}
        require(len(result) == len(rows), code)
        return result


    def count(value):
        return type(value) is int and value >= 0


    def labels(row, schema):
        for key in ("relation", "grade_comparison"):
            require(row[key] in schema["properties"][key]["enum"], "research_label")
        return row["relation"], row["grade_comparison"]


    def descriptor(node):
        return {"id": node["id"], "code": node["statement_code"],
                "description_sha256": node["description_sha256"], "case_uri": node["case_uri"],
                "license": node["license"], "source_version": node["source_version"]}


    def side_summary(node):
        return {"code": node["statement_code"], "grades": node["grades"],
                "case_uri": node["case_uri"]}

    pins = {o["path"]: o["git_blob_sha256"] for o in manifest["evidence_objects"]}
    primary_raw = profile.primary_bytes
    require(sha(primary_raw) == profile.task_sha256, "research_primary_digest")
    primary = json.loads(primary_raw)
    primary_by_id = unique(primary, "task_id", "research_primary_duplicate")
    require(len(primary_by_id) == len(primary), "research_primary_population")
    for t in primary:
        require(t["task_id"] == task_id(t["washington"]["node"]["id"],
                                         t["virginia"]["node"]["id"]), "research_task_identity")

    frozen = experiment.frozen_tasks()
    ids = {t["task_id"] for t in frozen}
    nodes, evidence = experiment.method.descriptors(frozen)
    validators = experiment.validators()
    prepared = experiment.historical_preparation()
    preparation = unique(prepared["tasks"], "task_id", "research_preparation_duplicate")
    old, comparison, assessment = decode_historical_research(
        *read_historical_evidence(experiment=experiment, manifest=manifest))
    old_attempts = unique(old["attempts"], "task_id", "research_history_duplicate")
    old_comparisons = unique(old["comparisons"], "task_id", "research_history_comparison_duplicate")
    results = unique(comparison["tasks"], "task_id", "research_comparison_duplicate")
    reviews = unique(assessment["tasks"], "task_id", "research_assessment_duplicate")
    require(len(ids) == len(frozen) and ids <= set(primary_by_id)
            and all(set(rows) == ids for rows in
                    (preparation, old_attempts, old_comparisons, results, reviews)),
            "research_task_coverage")
    require(prepared["verified_descriptors"] == len(nodes), "research_descriptor_coverage")
    require(old["source"]["nodes_sha256"] == prepared["source_sha256"] ==
            comparison["source"]["nodes_sha256"] == profile.source_sha256
            and old["source"]["primary_tasks_sha256"] == comparison["source"]["tasks_sha256"] ==
            profile.task_sha256 and assessment["source"] == comparison["source"],
            "research_source_binding")
    require(assessment["protocol"]["baseline_blob"] == profile.protocol_blob
            and assessment["verification"]["comparison_blob"] == pins[profile.historical.comparison_path]
            and comparison["historical"]["path"] == profile.historical.history_path
            and comparison["historical"]["blob"] == pins[profile.historical.history_path] == profile.historical.history_blob,
            "research_lineage")
    live = comparison["live"]
    require(assessment["verification"]["journal_head"] == live["result_commit"]
            and assessment["verification"]["bundle_sha256"] == live["bundle_sha256"]
            and all(HEX.fullmatch(live[k]) for k in ("result_commit", "bundle_sha256"))
            and type(live["run_id"]) is int and live["run_id"] > 0
            and type(live["job_id"]) is int and live["job_id"] > 0,
            "research_live_lineage")

    schema = experiment.decision_schema()
    request_hashes = set()
    historical_tokens = live_tokens = old_relation_matches = old_grade_matches = 0
    relation_unanimous = grade_unanimous = no_model_match = majority_disagrees = 0
    agreement = {v: {"relation_matches": 0, "grade_matches": 0, "both_match": 0, "n": 0}
                 for v in validators}
    new_requests = {(r["task_id"], r["validator"]): r for r in prepared["new_requests"]}
    require(len(new_requests) == len(prepared["new_requests"]) == profile.policy.max_requests,
            "research_new_request_duplicate")
    for tid in sorted(ids):
        task = primary_by_id[tid]
        prep, result, review = preparation[tid], results[tid], reviews[tid]
        attempt, old_comparison = old_attempts[tid], old_comparisons[tid]
        require(HEX.fullmatch(prep["payload_sha256"])
                and prep["payload_sha256"] == result["payload_sha256"] == review["payload_sha256"],
                "research_payload_binding")
        primary_ids = set()
        for side, short in (("washington", "wa"), ("virginia", "va")):
            node = task[side]["node"]
            primary_ids.add(node["id"])
            require(result[short] == review[short] == side_summary(node)
                    and old_comparison[short + "_code"] == node["statement_code"],
                    "research_task_metadata")

        requests = unique(prep["requests"], "validator", "research_request_duplicate")
        model_results = unique(result["validators"], "validator", "research_validator_duplicate")
        model_review = unique(review["validator_comparison"], "validator", "research_review_duplicate")
        require(set(requests) == set(model_results) == set(model_review) == set(validators),
                "research_validator_coverage")
        identity, historical = attempt["identity"], attempt["result"]
        old_decision = historical["decision"]
        old_labels = labels(old_decision, schema)
        usage = historical["usage"]
        require(attempt["state"] == "provisional" and identity["task_id"] == tid
                and identity["provider"] == attempt["provider"] == validators[profile.historical.baseline_validator].provider.id
                and identity["model"] == validators[profile.historical.baseline_validator].model.name
                and attempt["attempt_id"] == digest(identity)
                and identity["request_sha256"] == attempt["request_sha256"] == requests[profile.historical.baseline_validator]["request_sha256"]
                and historical["source_sha256"] == profile.source_sha256
                and historical["primary_tasks_sha256"] == profile.task_sha256,
                "research_history_binding")
        require(all(count(usage[k]) for k in ("input_tokens", "output_tokens", "total_tokens"))
                and usage["total_tokens"] == usage["input_tokens"] + usage["output_tokens"]
                and attempt["actual_tokens"] == usage["total_tokens"] == prep["historical_actual_tokens"]
                and attempt["token_reservation"] == prep["historical_reserved_tokens"] ==
                requests[profile.historical.baseline_validator]["reservation_floor"], "research_history_tokens")
        require((old_comparison["baseline_relation"], old_comparison["baseline_grade"]) == old_labels
                and old_comparison["prior_relation"] in schema["properties"]["relation"]["enum"]
                and old_comparison["prior_grade"] in schema["properties"]["grade_comparison"]["enum"]
                and old_comparison["relation_agreement"] is (old_comparison["prior_relation"] == old_labels[0])
                and old_comparison["grade_agreement"] is (old_comparison["prior_grade"] == old_labels[1])
                and old_comparison["adjudication_status"] == "pending_independent_review",
                "research_history_comparison")
        old_relation_matches += old_comparison["relation_agreement"]
        old_grade_matches += old_comparison["grade_agreement"]

        decision = review["reviewer_decision"]
        reviewed_labels = labels(decision, schema)
        cited = unique(review["source_descriptors"], "id", "research_review_descriptor_duplicate")
        require(len(decision["evidence_ids"]) == len(set(decision["evidence_ids"]))
                and set(decision["evidence_ids"]) == set(cited)
                and primary_ids <= set(cited) <= set(evidence[tid])
                and all(cited[i] == descriptor(evidence[tid][i]) for i in cited),
                "research_review_evidence")
        wa_grades, va_grades = (set(task[s]["node"]["grades"].split(";"))
                                for s in ("washington", "virginia"))
        require(reviewed_labels[1] == ("same_or_overlapping" if wa_grades & va_grades else "different"),
                "research_review_grade_convention")
        require(review["status"] == "ai_assisted_source_review_completed"
                and review["canonical_relation"] is None
                and result["review_status"] == "pending_scientific_review",
                "research_provisional_status")

        relations, grades = [], []
        for name, validator in validators.items():
            req, row, scored = requests[name], model_results[name], model_review[name]
            req_hash = req["request_sha256"]
            require(HEX.fullmatch(req_hash) and req_hash not in request_hashes
                    and row["request_sha256"] == req_hash
                    and row["model"] == scored["model"] == validator.model.name
                    and validator.provider.id == profile.policy.provider_id
                    and count(req["request_bytes"]) and req["request_bytes"] > 0
                    and req["reservation_floor"] == req["request_bytes"] + validator.max_output
                    and count(row["tokens"]), "research_request_binding")
            request_hashes.add(req_hash)
            model_labels = labels(row, schema)
            require(labels(scored, schema) == model_labels, "research_assessment_model_labels")
            relations.append(model_labels[0])
            grades.append(model_labels[1])
            if name == profile.historical.baseline_validator:
                require(row["origin"] == "historical_frozen"
                        and model_labels == old_labels and row["tokens"] == attempt["actual_tokens"],
                        "research_historical_result")
                historical_tokens += row["tokens"]
            else:
                new = new_requests.pop((tid, name), None)
                require(new == dict(req, task_id=tid, payload_sha256=prep["payload_sha256"],
                                    reserved_tokens=req["reservation_floor"] + profile.policy.reservation_margin)
                        and row["origin"] == "live_" + str(live["run_id"])
                        and row["tokens"] <= new["reserved_tokens"], "research_live_result")
                live_tokens += row["tokens"]
            rm, gm = model_labels[0] == reviewed_labels[0], model_labels[1] == reviewed_labels[1]
            require(scored["relation_matches_review"] is rm and scored["grade_matches_review"] is gm,
                    "research_assessment_agreement")
            totals = agreement[name]
            totals["relation_matches"] += rm
            totals["grade_matches"] += gm
            totals["both_match"] += rm and gm
            totals["n"] += 1

        ru, gu = len(set(relations)) == 1, len(set(grades)) == 1
        require(result["relation_unanimous"] is ru and result["grade_unanimous"] is gu,
                "research_unanimity")
        relation_unanimous += ru
        grade_unanimous += gu
        no_model_match += reviewed_labels[0] not in relations
        majority, votes = Counter(relations).most_common(1)[0]
        majority_disagrees += votes >= 2 and majority != reviewed_labels[0]

    n = len(ids)
    require(not new_requests and len(request_hashes) == n * len(validators),
            "research_request_coverage")
    require(old["summary"]["pairs"] == comparison["historical"]["results"] == n
            and old["summary"]["actual_tokens"] == comparison["historical"]["reported_tokens"] == historical_tokens
            and old["summary"]["relation_agreements"] == old_relation_matches
            and old["summary"]["grade_agreements"] == old_grade_matches
            and live["results"] == prepared["allocated_requests"] == n * (len(validators) - 1)
            and live["reported_tokens"] == live_tokens
            and live["reserved_tokens"] == prepared["allocated_tokens"] == profile.policy.reserved_tokens
            and live["overruns"] == 0, "research_token_and_count_totals")
    require(comparison["comparison"] == {"tasks": n, "results": len(request_hashes),
            "relation_unanimous": relation_unanimous, "grade_unanimous": grade_unanimous,
            "relation_disagreement_tasks": n - relation_unanimous,
            "grade_disagreement_tasks": n - grade_unanimous, "missing": 0,
            "scientific_review_pending": n, "majority_acceptance": False, "canonical_changes": 0}
            and comparison["comparison"]["majority_acceptance"] is False,
            "research_comparison_summary")
    require(assessment["summary"] == {"reviewed": n, "canonical_accepted": 0,
            "model_agreement_with_review": agreement, "all_three_relation_unanimity": relation_unanimous,
            "relation_labels_with_no_model_match": no_model_match,
            "majority_relation_disagrees_with_review": majority_disagrees,
            "relation_and_grade_match_counts_are_descriptive_only": True}
            and assessment["summary"]["relation_and_grade_match_counts_are_descriptive_only"] is True,
            "research_assessment_summary")
    require(old["summary"]["accepted_labels"] == old["summary"]["canonical_changes"] ==
            prepared["canonical_changes"] == assessment["verification"]["canonical_changes"] ==
            assessment["verification"]["provider_calls"] == assessment["verification"]["journal_writes"] == 0
            and prepared["execution_authorized"] is False
            and assessment["reviewer"]["human_expert_review"] is False
            and assessment["reviewer"]["gold_standard"] is False,
            "research_no_canonical_acceptance")
    return {"primary_tasks": len(primary), "pilot_tasks": n, "validators": len(validators),
            "request_hashes_linked": len(request_hashes), "historical_tokens": historical_tokens,
            "live_reported_tokens": live_tokens, "canonical_changes": 0, "provider_calls": 0,
            "source_text_reconstructed": False, "remote_receipt_reverified": False}


def main():
    from validate_manifest import MANIFEST
    from review import task_id
    manifest = json.loads((ROOT / MANIFEST).read_bytes())
    return verify_historical_research(experiment=historical_experiment(), manifest=manifest, task_id=task_id)


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True))
