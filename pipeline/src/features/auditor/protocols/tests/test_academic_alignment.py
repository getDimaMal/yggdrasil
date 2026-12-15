import copy
from dataclasses import replace

import pytest
from features.auditor.auditor_utils import ValidationError, digest, encode
from features.auditor.models.wire_protocol import build_failure
from features.auditor.protocols import academic_alignment
from features.auditor.tests.fixtures import DECISION, EXPERIMENT, envelope


@pytest.fixture
def prepared():
    return [EXPERIMENT.prepare_synthetic(n) for n in EXPERIMENT.get_validators()]


def test_agreement_never_accepts(prepared):
    records = [EXPERIMENT.normalize(p, encode(envelope(p))) for p in prepared]
    result = EXPERIMENT.compare(prepared, records)
    assert result["relation_agreement"]
    assert result["grade_agreement"]
    assert len(result["validators"]) == 3
    assert len(result["pairwise"]) == 3
    assert all(x["relation_agreement"] for x in result["pairwise"])
    assert result["accepted_relation"] is None
    assert result["canonical_changes"] == 0
    assert result["status"] == "pending_independent_review"


def test_handles_disagreement(prepared):
    g, q, s = prepared
    a = EXPERIMENT.normalize(g, encode(envelope(g)))
    b = EXPERIMENT.normalize(q, encode(envelope(q, dict(DECISION, relation="unrelated"))))
    c = EXPERIMENT.normalize(s, encode(envelope(s)))
    result = EXPERIMENT.compare(prepared, [a, b, c])
    assert not result["relation_agreement"]
    assert sum(x["relation_agreement"] for x in result["pairwise"]) == 1
    assert result["accepted_relation"] is None


@pytest.mark.parametrize("scenario", ["one", "two", "failure"])
def test_handles_missing_receipts(prepared, scenario):
    g, q, _ = prepared
    a = EXPERIMENT.normalize(g, encode(envelope(g)))
    b = EXPERIMENT.normalize(q, encode(envelope(q, dict(DECISION, relation="unrelated"))))
    cases = {"one": [a], "two": [a, b], "failure": [a, build_failure(q, "unavailable")]}
    r = EXPERIMENT.compare(prepared, cases[scenario])
    assert r["relation_agreement"] is None
    assert r["status"] == "incomplete"
    assert r["accepted_relation"] is None


def test_rejects_incomparable_and_duplicate_receipts(prepared):
    g, q, s = prepared
    a = EXPERIMENT.normalize(g, encode(envelope(g)))
    with pytest.raises(ValidationError, match="incomparable_inputs"):
        EXPERIMENT.compare([g, replace(q, payload_sha256="other"), s], [a])
    with pytest.raises(ValidationError, match="receipt_binding"):
        EXPERIMENT.compare(prepared, [a, a])
    tampered = copy.deepcopy(a)
    tampered["identity"]["request_sha256"] = "other"
    with pytest.raises(ValidationError, match="receipt_binding"):
        EXPERIMENT.compare(prepared, [tampered])
    with pytest.raises(ValidationError, match="unsupported_configuration"):
        EXPERIMENT.prepare_synthetic("gemini")


def test_rejects_model_aliasing(prepared):
    g, q, s = prepared
    a = EXPERIMENT.normalize(q, encode(envelope(q)))
    b = EXPERIMENT.normalize(s, encode(envelope(s)))
    result = EXPERIMENT.compare(prepared, [a, b])
    assert result["validators"]["validator-c"]["status"] == "provisional"
    tampered = copy.deepcopy(a)
    tampered["identity"]["validator_id"] = s.validator.id
    with pytest.raises(ValidationError, match="receipt_binding"):
        EXPERIMENT.compare(prepared, [tampered])
    with pytest.raises(ValidationError, match="validator_set"):
        EXPERIMENT.compare([g, q, q], [])
    with pytest.raises(ValidationError, match="model_identity"):
        EXPERIMENT.normalize(s, encode(envelope(q)))


@pytest.mark.parametrize(
    ("task_id", "count"), [("different-study-a", 2), ("different-study-b", 4)]
)
def test_supports_variable_validator_cohort_and_inputs(task_id, count):
    from features.auditor.models.catalog_model import Model, Provider, Validator
    from features.auditor.models.request_model import PreparedRequest
    from features.auditor.protocols import academic_alignment as method

    # Same codec, unrelated synthetic data, provider and protocol identity.
    def node(i, description):
        return {
            "id": i,
            "statement_code": i,
            "grades": "6",
            "description_sha256": digest(description.encode()),
        }

    schema = EXPERIMENT.get_protocol()[0]["response_format"]["json_schema"]["schema"]
    provider = Provider(
        "offline-provider",
        "https://example.invalid/chat",
        "FIXTURE_API_KEY",
        "chat-completions-reasoning-v1",
    )
    decision = dict(DECISION, evidence_ids=["X", "Y"])
    task = {
        "task_id": task_id,
        "left": {"node": node("X", "first"), "ancestors_by_distance": []},
        "right": {"node": node("Y", "second"), "ancestors_by_distance": []},
    }
    payload, primary, evidence = method.render_payload(task, {"X": "first", "Y": "second"})
    cohort = {}
    prepared = []
    for i in range(count):
        v = Validator(
            "validator-" + str(i),
            Model("model-" + str(i), provider.id, "fixture/model-" + str(i)),
            provider,
            "alignment-test-v1",
            50,
            "low",
        )
        cohort[v.id] = v
        prepared.append(
            PreparedRequest(
                v,
                task_id,
                "synthetic",
                "",
                "",
                "a" * 64,
                digest(encode(payload)),
                primary,
                evidence,
                encode({"model": v.model.name, "payload": payload}),
            )
        )
    records = [
        {"identity": p.identity, "status": "provisional", "decision": decision}
        for p in prepared
    ]
    kwargs = dict(expected_validators=cohort, schema=schema, protocol_id="alignment-test-v1")
    result = method.compare(prepared, records, **kwargs)
    assert len(result["pairwise"]) == count * (count - 1) // 2
    assert result["relation_agreement"]
    assert result["accepted_relation"] is None
    assert result["canonical_changes"] == 0
    assert method.compare(prepared, records[:-1], **kwargs)["status"] == "incomplete"
    with pytest.raises(ValidationError, match="validator_set"):
        method.compare(prepared[:-1], records[:-1], **kwargs)
    with pytest.raises(ValidationError, match="receipt_binding"):
        method.compare(prepared, records + records[:1], **kwargs)


def test_binds_context_and_rejects_invalid_descriptions():
    def node(i, text):
        return {
            "id": i,
            "statement_code": i,
            "grades": "2",
            "description_sha256": digest(text.encode()),
        }

    task = {
        "left": {"node": node("A", "first"), "ancestors_by_distance": [[node("C", "context")]]},
        "right": {"node": node("B", "second"), "ancestors_by_distance": []},
    }
    descriptions = {"A": " first ", "B": "second", "C": "context"}
    payload, primary, evidence = academic_alignment.render_payload(task, descriptions)
    assert primary == ("A", "B")
    assert evidence == ("A", "B", "C")
    assert payload["left"]["ancestors_by_distance"][0][0]["description"] == "context"
    with pytest.raises(ValidationError, match="description_digest"):
        academic_alignment.render_payload(task, {"A": "first", "B": "second"})
    with pytest.raises(ValidationError, match="unexpected_description_id"):
        academic_alignment.render_payload(task, dict(descriptions, D="extra"))


@pytest.mark.parametrize(("a", "b"), [("europe", "china"), ("russia", "america")])
def test_is_ordered_deterministic_and_source_independent(a, b):
    def context(ident, framework):
        return {"node": {"id": ident, "framework_id": framework}, "ancestors_by_distance": []}

    left, right = context(a, a), context(b, b)
    task = academic_alignment.build_task(left, right)
    assert task == academic_alignment.build_task(copy.deepcopy(left), right)
    assert set(task) == {"task_id", "left", "right"}
    assert task["task_id"] != academic_alignment.build_task(right, left)["task_id"]
    changed = dict(left, ancestors_by_distance=[[{"id": "ancestor"}]])
    assert task["task_id"] != academic_alignment.build_task(changed, right)["task_id"]
    assert academic_alignment.get_evidence_ids(task)[0] == (a, b)
    with pytest.raises(ValidationError, match="alignment_task"):
        academic_alignment.build_task(left, left)


@pytest.mark.parametrize("scenario", ["legacy", "mixed", "missing-right"])
def test_rejects_legacy_or_mixed_task_shape(scenario):
    task = EXPERIMENT.get_tasks()[0]
    invalid = {
        "legacy": {"washington": task["left"], "virginia": task["right"]},
        "mixed": dict(task, washington=task["left"]),
        "missing-right": dict(task, right=None),
    }[scenario]
    with pytest.raises(ValidationError, match="alignment_task"):
        academic_alignment.render_payload(invalid, {})


def test_accepts_current_scientific_contract():
    academic_alignment.validate_protocol(EXPERIMENT.get_protocol()[0])


@pytest.mark.parametrize(
    "changes",
    [
        {"version": 1},
        {"version": True},
        {"protocol_id": "different-method"},
        {"payload": {"sides": ["right", "left"]}},
    ],
    ids=["version", "boolean-version", "method", "side-order"],
)
def test_rejects_incompatible_scientific_contract(changes):
    proto = EXPERIMENT.get_protocol()[0]
    with pytest.raises(ValidationError, match="alignment_protocol"):
        academic_alignment.validate_protocol(dict(proto, **changes))


def test_rejects_legacy_scientific_contract_label():
    bad = copy.deepcopy(EXPERIMENT.get_protocol()[0])
    properties = bad["response_format"]["json_schema"]["schema"]["properties"]
    properties["relation"]["enum"][1] = "wa_broader"
    with pytest.raises(ValidationError, match="alignment_protocol"):
        academic_alignment.validate_protocol(bad)


@pytest.mark.parametrize("label", ["left_broader", "left_narrower"])
def test_accepts_directional_labels(label):
    prepared = EXPERIMENT.prepare_synthetic("validator-a")
    decision = dict(DECISION, relation=label)
    assert EXPERIMENT.validate_decision(prepared, decision) == decision


def test_rejects_legacy_labels():
    prepared = EXPERIMENT.prepare_synthetic("validator-a")
    with pytest.raises(ValidationError, match="response_label"):
        EXPERIMENT.validate_decision(prepared, dict(DECISION, relation="wa_broader"))
    bad = dict(DECISION)
    bad["wa_components"] = bad.pop("left_components")
    with pytest.raises(ValidationError, match="response_schema"):
        EXPERIMENT.validate_decision(prepared, bad)
