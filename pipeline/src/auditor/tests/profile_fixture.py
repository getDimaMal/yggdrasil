"""Self-contained current-format experiment fixture; no trial data or external I/O."""
import json
from pathlib import Path

from auditor import compose_experiment
from auditor.models.catalog import parse_catalog, resolve_validator
from auditor.models.integrity import digest, encode, require
from auditor.models.wire import build_request
from auditor.protocols import academic_alignment


def blob(raw):
    return digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)


def write_json(root, path, value):
    # Validator ordering is part of the current snapshot contract.
    raw = json.dumps(value, ensure_ascii=False).encode()
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    return raw


class ProfileFixture:
    """Fabricate a complete current-format profile and deterministic source reader.

    The fixture's source, endpoint, credential reference, models and experiment
    identity are invented. The actual loader, wire builder, scientific payload
    renderer and reconstruction checks are exercised without real inference.
    """
    def __init__(self, root, *, task_count=1):
        require(type(task_count) is int and 1 <= task_count <= 4, "fixture_task_count")
        self.root = root = Path(root)
        self.version = "fixture-source-v1"
        self.url = "https://source.example.invalid/fixture.json"
        self.protocol_id = "fixture-alignment"
        self.experiment_id = "offline-profile-fixture"
        self.scope = "fixture_alignment"
        self.margin = 256
        self.descriptions = {}
        self.tasks = []
        for n in range(task_count):
            task = {"task_id": "fixture-pair-" + str(n)}
            for side, prefix in (("washington", "wa"), ("virginia", "va")):
                ident = prefix + "-" + str(n)
                description = f"Fixture requirement {n}: compare integer addition."
                self.descriptions[ident] = description
                node = {"id": ident, "statement_code": ident, "grades": "2",
                        "description_sha256": digest(description.encode()),
                        "source_version": self.version}
                task[side] = {"node": node, "ancestors_by_distance": []}
            self.tasks.append(task)
        self.source_rows = [{"identifier": ident, "properties": {"description": value}}
                            for ident, value in self.descriptions.items()]
        self.source_sha = digest(encode(self.source_rows))
        self.protocol = {"schema": "scientific-protocol", "version": 1,
            "protocol_id": self.protocol_id, "payload": {"sides": ["washington", "virginia"]},
            "system_instructions": "Compare the supplied fixture requirements.",
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "educational_relation", "strict": True,
                "schema": {"type": "object", "additionalProperties": False,
                    "required": ["relation", "grade_comparison", "rationale",
                                 "wa_components", "va_components", "evidence_ids"],
                    "properties": {
                        "relation": {"type": "string", "enum": ["equivalent", "wa_broader",
                            "wa_narrower", "partial_overlap", "related_not_overlapping",
                            "unrelated", "insufficient_evidence"]},
                        "grade_comparison": {"type": "string", "enum": ["same_or_overlapping",
                            "different", "not_comparable", "unknown"]},
                        "rationale": {"type": "string"},
                        **{k: {"type": "array", "items": {"type": "string"}}
                           for k in ("wa_components", "va_components", "evidence_ids")}}}}}}
        names = ["validator-a", "validator-b", "validator-c"]
        self.snapshot = {"schema": "validator-config-snapshot", "version": 1,
            "protocol_id": self.protocol_id,
            "providers": {"fixture-provider": {"endpoint": "https://provider.example.invalid/v1/chat",
                "key_name": "FIXTURE_API_KEY", "wire_protocol": "chat-completions-reasoning-v1"}},
            "models": {v: {"provider_id": "fixture-provider", "model_name": "fixture/" + v}
                       for v in names},
            "validators": {v: {"model_id": v, "max_output": 500} for v in names},
            "cohorts": {"fixture": names}}
        providers, models = parse_catalog(self.snapshot["providers"], self.snapshot["models"])
        self.rows = []
        for task in self.tasks:
            descriptions = {node: self.descriptions[node]
                            for node in academic_alignment.evidence_ids(task)[1]}
            payload, _, _ = academic_alignment.render_payload(task, descriptions)
            for name in names:
                validator = resolve_validator(providers, models, validator_id=name,
                    protocol_id=self.protocol_id, **self.snapshot["validators"][name])
                body = build_request(validator, self.protocol["system_instructions"],
                    self.protocol["response_format"], payload, strict_privacy=True)
                floor = len(body) + validator.max_output
                self.rows.append({"validator": name, "task_id": task["task_id"],
                    "request_bytes": len(body), "request_sha256": digest(body),
                    "payload_sha256": digest(encode(payload)), "reservation_floor": floor,
                    "reserved_tokens": floor + self.margin})
        def reference(name, value, *, raw_sha=False):
            path = "data/fixtures/" + name + ".json"
            raw = write_json(root, path, value)
            return {"path": path, ("sha256" if raw_sha else "git_blob_sha256"):
                    digest(raw) if raw_sha else blob(raw)}
        tasks_ref = reference("tasks", self.tasks, raw_sha=True)
        rights = {"schema": "source-rights-v1", "execution_authorized": False,
                  "nodes_sha256": self.source_sha, "primary_tasks_sha256": tasks_ref["sha256"],
                  "source_url": self.url, "release": self.version,
                  "reviewed_at": "2026-01-01", "dataset": "Synthetic fixture",
                  "evidence": [], "dataset_catalog": {}, "permissions": {},
                  "decision": "source_rights_evidence_only", "note": "No real source rights or execution authority."}
        self.document = {"schema": "experiment-profile", "version": 2,
            "experiment_id": self.experiment_id, "protocol_id": self.protocol_id,
            "scope": self.scope, "preparation_schema": "experiment-preparation",
            "inputs": {"protocol": reference("protocol", self.protocol), "tasks": tasks_ref,
                       "source_rights": reference("rights", rights),
                       "validator_snapshot": reference("validator-snapshot", self.snapshot)},
            "validators": {"cohort": "fixture", "ids": names},
            "execution_policy": {"provider_id": "fixture-provider", "spacing_seconds": 61,
                "max_batch_seconds": 1800, "reservation_margin": self.margin,
                "max_daily_requests": 1000, "max_approval_seconds": 3600,
                "reserved_tokens": sum(r["reserved_tokens"] for r in self.rows),
                "minute_tokens": 8000, "daily_tokens": 200000,
                "max_requests": len(self.rows), "paid_budget": 0},
            "preparation": {"schema": "experiment-preparation", "version": 1,
                "mode": "prepared_plan", "experiment_id": self.experiment_id,
                "source_sha256": self.source_sha,
                "task_ids": [t["task_id"] for t in self.tasks],
                "descriptor_count": len(self.descriptions), "request_validators": names,
                "new_requests": self.rows, "provider_calls": 0,
                "canonical_changes": 0, "execution_authorized": False}}
        path = "data/fixtures/experiment-profile.json"
        raw = write_json(root, path, self.document)
        self.entry = {"profile": path, "git_blob_sha256": blob(raw)}
        self.experiment = compose_experiment(profile_path=path,
            expected_blob=self.entry["git_blob_sha256"], repository_root=root,
            method=academic_alignment)

    def source_stream(self, consume, sha, *, url):
        require(sha == self.source_sha and url == self.url, "fixture_source_binding")
        for row in self.source_rows:
            consume(row)

    def verify_node(self, node, properties, *, source_version):
        description = properties["description"]
        require(source_version == self.version == node["source_version"]
                and digest(description.encode()) == node["description_sha256"],
                "fixture_description_binding")
        return description
