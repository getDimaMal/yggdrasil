"""Application-level preparation, reconstruction and historical evidence binding.

The caller supplies the reviewed profile and scientific method explicitly.
The frozen v1 serialization remains unchanged; no execution authority here.
"""
from dataclasses import dataclass
import json
from types import MappingProxyType
from auditor.models.context import ExperimentInputs, ExperimentProfile, ProspectiveProfile
from auditor.models.contracts import PreparedRequest, ReceiptIdentity, ValidationError, REQUEST_LIMIT
from auditor.models.integrity import encode, digest, HEX, require, positive
from auditor.models.wire import build_request, normalize as normalize_response
from auditor.adapters.transport import TOTAL_SECONDS


@dataclass(frozen=True)
class Experiment:
    profile: ExperimentInputs
    method: object

    def __post_init__(self):
        require(type(self.profile) in (ExperimentProfile, ProspectiveProfile), "experiment_profile")
        profile = self.profile
        # The composition loader independently verifies these anchors. Also
        # reject inconsistent immutable views passed across service boundaries.
        require(digest(profile.primary_bytes) == profile.task_sha256, "profile_task_digest")
        pins = [(profile.protocol_bytes, profile.protocol_blob),
                (profile.preparation_bytes, profile.preparation_blob)]
        if type(profile) is ExperimentProfile:
            pins.extend(((profile.history_bytes, profile.history_blob),
                         (profile.comparison_bytes, profile.comparison_blob),
                         (profile.assessment_bytes, profile.assessment_blob)))
        else:
            require(isinstance(profile.profile_blob, str) and HEX.fullmatch(profile.profile_blob),
                    "profile_digest")
        for raw, pin in pins:
            require(digest(b"blob " + str(len(raw)).encode() + b"\0" + raw) == pin,
                    "profile_evidence_digest")
        selected = self.frozen_tasks()
        all_tasks = {t["task_id"]: t for t in json.loads(profile.primary_bytes)}
        require(bool(selected) and len({t["task_id"] for t in selected}) == len(selected)
                and all(all_tasks.get(t["task_id"]) == t for t in selected), "profile_task_selection")
        require(all(n["source_version"] == profile.source_version
                    for n in self.method.descriptors(selected)[0].values()), "profile_source_version")
        require(profile.policy.paid_budget == 0 and
                0 < profile.policy.reserved_tokens <= profile.policy.daily_tokens
                and 0 < profile.policy.spacing_seconds < profile.policy.max_batch_seconds,
                "profile_resource_policy")
        validators = self.historical_validators()
        require(len(validators) == len(self.profile.validators)
                and (type(profile) is ProspectiveProfile
                    or tuple(validators) == (profile.baseline_validator, *profile.new_validators))
                and all(v.protocol_id == self.profile.protocol_id for v in validators.values()),
                "profile_validator_binding")
        self.load_frozen_preparation()

    def historical_validators(self):
        return MappingProxyType({v.id: v for v in self.profile.validators})

    def pilot_validators(self):
        return self.historical_validators()

    def baseline(self):
        return json.loads(self.profile.protocol_bytes), digest(self.profile.protocol_bytes)

    def frozen_tasks(self):
        return json.loads(self.profile.selected_tasks_bytes)

    def prepare_synthetic(self, validator_id):
        task_id, payload, primary, evidence = self.method.synthetic_payload()
        return self.prepare(validator_id, task_id, payload, primary, evidence, "synthetic")

    def decision_schema(self):
        return self.baseline()[0]["response_format"]["json_schema"]["schema"]

    def validate_decision(self, prepared, decision):
        return self.method.validate_decision(prepared, decision, schema=self.decision_schema())

    def validate_live_decision(self, prepared, decision):
        self.validate_decision(prepared, decision)
        require("OFFLINE FIXTURE ONLY" not in decision["rationale"], "result_fixture_marker")

    def normalize(self, prepared, raw):
        return normalize_response(prepared, raw, validate_decision=self.validate_decision)

    def compare(self, prepared, records):
        return self.method.compare(prepared, records, expected_validators=self.pilot_validators(),
            schema=self.decision_schema(), protocol_id=self.profile.protocol_id)

    def prepare(self, validator_id, task_id, payload, primary, evidence, scope):
        validators = self.historical_validators()
        if validator_id not in validators or scope not in ("synthetic", self.profile.scope):
            raise ValidationError("unsupported_configuration")
        validator = validators[validator_id]
        proto, protocol_sha = self.baseline()
        raw = build_request(validator, proto["system_instructions"], proto["response_format"],
                            payload, strict_privacy=scope == self.profile.scope)
        return PreparedRequest(validator, task_id, scope, self.profile.source_sha256 if scope == self.profile.scope else "",
                        self.profile.task_sha256 if scope == self.profile.scope else "", protocol_sha,
                        digest(encode(payload)), primary, evidence, raw)


    def prepare_review(self, validator_id, task_id, descriptions, *, public_training=False):
        """Prepare a pinned research request offline; public-training routing is disabled."""
        if type(public_training) is not bool:
            raise ValidationError("public_training_policy")
        task = next((t for t in self.frozen_tasks() if t["task_id"] == task_id), None)
        if task is None:
            raise ValidationError("task_outside_pilot")
        if public_training:
            raise ValidationError("public_training_provider")
        payload, primary, evidence = self.method.render_payload(task, descriptions)
        return self.prepare(validator_id, task_id, payload, primary, evidence, self.profile.scope)

    def load_frozen_preparation(self):
        if type(self.profile) is ProspectiveProfile:
            return self._prospective_preparation()
        report = json.loads(self.profile.preparation_bytes)
        policy = self.profile.policy
        require(report["schema"] == self.profile.preparation_schema
                and report["cohort"] == policy.provider_id + "_only"
                and report["source_sha256"] == self.profile.source_sha256
                and report["mode"] == "source_reconstruction_only"
                and report["verified_descriptors"] == len(self.method.descriptors(self.frozen_tasks())[0])
                and report["historical_matches"] == len(self.frozen_tasks())
                and report["provider_calls"] == report["canonical_changes"] == report["paid_budget"] == policy.paid_budget == 0
                and report["execution_authorized"] is False
                and report["allocated_requests"] == policy.max_requests
                and report["allocated_tokens"] == policy.reserved_tokens
                and report["local_minute_tokens"] == policy.minute_tokens
                and report["local_daily_tokens"] == policy.daily_tokens, "academic_evidence_scope")
        ids = [t["task_id"] for t in self.frozen_tasks()]
        require([t["task_id"] for t in report["tasks"]] == ids
                and all(t["historical_request_matches"] is True for t in report["tasks"]),
                "academic_task_set")
        rows = report["new_requests"]
        require([(r["task_id"], r["validator"]) for r in rows] ==
                [(tid, v) for tid in ids for v in self.profile.new_validators], "academic_request_set")
        require(len({r["request_sha256"] for r in rows}) == policy.max_requests
                and sum(r["reserved_tokens"] for r in rows) == policy.reserved_tokens,
                "academic_reservation")
        for task in report["tasks"]:
            require([r["validator"] for r in task["requests"]] == list(self.pilot_validators()),
                    "academic_task_cohort")
            for r in task["requests"][1:]:
                expected = dict(r, task_id=task["task_id"],
                    payload_sha256=task["payload_sha256"], reserved_tokens=r["reservation_floor"]+policy.reservation_margin)
                require(expected in rows and HEX.fullmatch(r["request_sha256"])
                        and r["reservation_floor"] == r["request_bytes"]+self.pilot_validators()[r["validator"]].max_output
                        and expected["reserved_tokens"] <= policy.minute_tokens, "academic_reservation")
        return report

    def _prospective_preparation(self):
        """Check exact request coverage and conservative bounds without outcomes."""
        profile = self.profile
        policy = profile.policy
        report = json.loads(profile.preparation_bytes)
        ids = [t["task_id"] for t in self.frozen_tasks()]
        validators = self.pilot_validators()
        require(isinstance(report, dict) and set(report) == {
                    "schema", "version", "mode", "experiment_id", "source_sha256",
                    "task_ids", "descriptor_count", "new_requests", "provider_calls",
                    "canonical_changes", "execution_authorized"}
                and report["schema"] == profile.preparation_schema == "experiment-preparation"
                and type(report["version"]) is int and report["version"] == 1
                and report["mode"] == "prospective_plan"
                and report["experiment_id"] == profile.experiment_id
                and report["source_sha256"] == profile.source_sha256
                and report["task_ids"] == ids
                and type(report["descriptor_count"]) is int
                and report["descriptor_count"] == len(self.method.descriptors(self.frozen_tasks())[0])
                and type(report["provider_calls"]) is int and report["provider_calls"] == 0
                and type(report["canonical_changes"]) is int and report["canonical_changes"] == 0
                and report["execution_authorized"] is False, "prospective_preparation")
        require(profile.scope != "synthetic" and
                all(v.provider.id == policy.provider_id for v in validators.values())
                and all(positive(getattr(policy, k)) for k in (
                    "reserved_tokens", "minute_tokens", "daily_tokens", "spacing_seconds",
                    "max_batch_seconds", "max_requests", "reservation_margin",
                    "max_daily_requests", "max_approval_seconds"))
                and type(policy.paid_budget) is int and policy.paid_budget == 0
                and 0 < policy.max_requests <= min(12, policy.max_daily_requests)
                and policy.spacing_seconds >= 61
                and policy.max_batch_seconds >= (
                    policy.max_requests * (TOTAL_SECONDS + 10)
                    + (policy.max_requests - 1) * policy.spacing_seconds)
                and policy.max_batch_seconds < policy.max_approval_seconds
                and policy.reserved_tokens <= policy.daily_tokens, "prospective_resource_policy")
        rows = report["new_requests"]
        require(isinstance(rows, list) and all(isinstance(r, dict) and set(r) == {
                    "validator", "request_bytes", "request_sha256", "reservation_floor",
                    "task_id", "payload_sha256", "reserved_tokens"} for r in rows),
                "academic_request_set")
        require(len(rows) == policy.max_requests and
                [(r["task_id"], r["validator"]) for r in rows] ==
                [(tid, v) for tid in ids for v in validators], "academic_request_set")
        for r in rows:
            require(isinstance(r["request_sha256"], str) and HEX.fullmatch(r["request_sha256"])
                    and isinstance(r["payload_sha256"], str) and HEX.fullmatch(r["payload_sha256"])
                    and positive(r["request_bytes"]) and r["request_bytes"] <= REQUEST_LIMIT
                    and positive(r["reservation_floor"])
                    and r["reservation_floor"] == r["request_bytes"] + validators[r["validator"]].max_output
                    and positive(r["reserved_tokens"])
                    and r["reserved_tokens"] == r["reservation_floor"] + policy.reservation_margin
                    and r["reserved_tokens"] <= policy.minute_tokens, "academic_reservation")
        require(len({r["request_sha256"] for r in rows}) == policy.max_requests
                and sum(r["reserved_tokens"] for r in rows) == policy.reserved_tokens
                and all(len({r["payload_sha256"] for r in rows if r["task_id"] == tid}) == 1
                        for tid in ids), "academic_reservation")
        return report

    def verify_reconstruction(self, report):
        """Check the live source reconstruction metadata against pinned evidence."""
        frozen = self.load_frozen_preparation()
        if type(self.profile) is ProspectiveProfile:
            require(encode(report) == encode(frozen), "academic_reconstruction_mismatch")
            return frozen
        require(all(encode(report.get(k)) == encode(frozen[k]) for k in (
            "mode", "cohort", "source_sha256", "verified_descriptors",
            "historical_matches", "tasks", "new_requests", "allocated_requests",
            "allocated_tokens", "local_minute_tokens", "local_daily_tokens",
            "paid_budget", "provider_calls", "canonical_changes", "execution_authorized")),
            "academic_reconstruction_mismatch")
        return frozen

    def frozen_reservations(self, prepared):
        """Bind only exact frozen requests, not a live claim or authorization."""
        report = self.load_frozen_preparation()
        prepared = tuple(prepared)
        require(len(prepared) == self.profile.policy.max_requests, "academic_request_set")
        expected = {(r["task_id"],r["validator"]):r for r in report["new_requests"]}
        reservations = {}
        for p in prepared:
            r = expected.pop((p.task_id, p.validator.id), None)
            require(r is not None and p.scope == self.profile.scope
                    and p.source_sha256 == self.profile.source_sha256 and p.tasks_sha256 == self.profile.task_sha256
                    and p.validator == self.pilot_validators()[r["validator"]]
                    and p.protocol_sha256 == self.baseline()[1]
                    and p.payload_sha256 == r["payload_sha256"]
                    and p.identity["request_sha256"] == r["request_sha256"]
                    and len(p.body) == r["request_bytes"], "academic_request_binding")
            # Rebuild from the pinned descriptions; the body alone is not authority.
            payload = json.loads(json.loads(p.body)["messages"][1]["content"])
            descriptions = self.method.payload_descriptions(payload)
            require(p == self.prepare_review(r["validator"], p.task_id, descriptions),
                    "academic_request_binding")
            reservations[r["request_sha256"]] = r["reserved_tokens"]
        require(not expected, "academic_request_set")
        return reservations

    def reconstruct(self, source_stream, verify_node, *, include_new=False):
        """Reconstruct verified source in memory; no model calls or output."""
        if type(self.profile) is ProspectiveProfile:
            require(include_new, "prospective_full_cohort_required")
        tasks=self.frozen_tasks()
        nodes,groups=self.method.descriptors(tasks)
        found={}
        def consume(row):
            ident=row["identifier"]
            if ident in nodes:
                require(ident not in found,"source_duplicate")
                found[ident]=verify_node(nodes[ident],row["properties"],source_version=self.profile.source_version)
        source_stream(consume, self.profile.source_sha256, url=self.profile.source_url)
        require(set(found)==set(nodes),"source_missing")
        if type(self.profile) is ProspectiveProfile:
            return self._reconstruct_prospective(tasks, groups, found, len(nodes))
        old=json.loads(self.profile.history_bytes)
        policy=self.profile.policy
        require(old["source"]["nodes_sha256"]==self.profile.source_sha256
            and old["source"]["primary_tasks_sha256"]==self.profile.task_sha256,"history_source")
        attempts={a["task_id"]:a for a in old["attempts"]}
        require(len(old["attempts"])==len(attempts)==len(tasks) and set(attempts)==set(groups),"history_coverage")
        reports=[]
        new_prepared=[]
        for task in tasks:
            tid=task["task_id"]
            previous=attempts[tid]
            require(previous["state"]=="provisional" and previous["provider"]==self.pilot_validators()[self.profile.baseline_validator].provider.id
                and previous["identity"]["model"]==self.historical_validators()[self.profile.baseline_validator].model.name,"history_model")
            result=previous["result"]
            require(result["source_sha256"]==self.profile.source_sha256 and result["primary_tasks_sha256"]==self.profile.task_sha256,
                    "history_source")
            descriptions={k:found[k] for k in groups[tid]}
            prepared=[self.prepare_review(n,tid,descriptions) for n in (self.pilot_validators() if include_new else (self.profile.baseline_validator,))]
            g=prepared[0]
            if include_new:
                new_prepared.extend(prepared[1:])
            self.validate_decision(g,result["decision"])
            require(all(p.payload_sha256==g.payload_sha256 for p in prepared),"payload_mismatch")
            matches=g.identity["request_sha256"]==previous["request_sha256"]
            require(matches,"history_request_mismatch")
            reports.append({"task_id":tid,"historical_request_matches":matches,
                "historical_actual_tokens":previous["actual_tokens"],
                "historical_reserved_tokens":previous["token_reservation"],
                "payload_sha256":g.payload_sha256,
                "requests":[{"validator":p.validator.id,"request_bytes":len(p.body),
                    "reservation_floor":len(p.body)+p.validator.max_output,
                    "request_sha256":p.identity["request_sha256"]} for p in prepared]})
        report={"mode":"source_reconstruction_only","verified_descriptors":len(nodes),
            "source_sha256":self.profile.source_sha256,"historical_matches":sum(r["historical_request_matches"] for r in reports),
            "tasks":reports,"provider_calls":0,"canonical_changes":0}
        if include_new:
            requests=[dict(r,task_id=t["task_id"],payload_sha256=t["payload_sha256"],reserved_tokens=r["reservation_floor"]+policy.reservation_margin) for t in reports for r in t["requests"] if r["validator"]!=self.profile.baseline_validator]
            require(len(requests)==policy.max_requests and len({r["request_sha256"] for r in requests})==policy.max_requests,"pilot_coverage")
            require(all(r["reserved_tokens"]<=policy.minute_tokens for r in requests),"minute_budget")
            require(sum(r["reserved_tokens"] for r in requests)<=policy.daily_tokens,"daily_budget")
            report.update(cohort=policy.provider_id+"_only",new_requests=requests,allocated_requests=policy.max_requests,
                          allocated_tokens=sum(r["reserved_tokens"] for r in requests),
                          local_minute_tokens=policy.minute_tokens,local_daily_tokens=policy.daily_tokens,
                          paid_budget=0,execution_authorized=False,
                          reservation_note="byte count plus output cap plus 256; local estimate, not provider token guarantee")
        return report,tuple(new_prepared)

    def _reconstruct_prospective(self, tasks, groups, found, descriptor_count):
        prepared = []
        rows = []
        policy = self.profile.policy
        for task in tasks:
            tid = task["task_id"]
            descriptions = {k: found[k] for k in groups[tid]}
            for validator in self.pilot_validators():
                p = self.prepare_review(validator, tid, descriptions)
                floor = len(p.body) + p.validator.max_output
                rows.append({"task_id": tid, "validator": validator,
                    "payload_sha256": p.payload_sha256, "request_sha256": p.identity["request_sha256"],
                    "request_bytes": len(p.body), "reservation_floor": floor,
                    "reserved_tokens": floor + policy.reservation_margin})
                prepared.append(p)
        report = {"schema": self.profile.preparation_schema, "version": 1,
            "mode": "prospective_plan", "experiment_id": self.profile.experiment_id,
            "source_sha256": self.profile.source_sha256,
            "task_ids": [t["task_id"] for t in tasks], "descriptor_count": descriptor_count,
            "new_requests": rows, "provider_calls": 0, "canonical_changes": 0,
            "execution_authorized": False}
        self.verify_reconstruction(report)
        self.frozen_reservations(prepared)
        return report, tuple(prepared)

    def frozen_receipt_views(self):
        tasks={t["task_id"]:t for t in self.frozen_tasks()}
        protocol_hash=self.baseline()[1]
        views={}
        attempts=[]
        for row in self.load_frozen_preparation()["new_requests"]:
            p=self.pilot_validators()[row["validator"]]
            task=tasks[row["task_id"]]
            primary,ids=self.method.evidence_ids(task)
            identity={"protocol":self.profile.protocol_id,"baseline_protocol_sha256":protocol_hash,
                "scope":self.profile.scope,"task_id":row["task_id"],"source_sha256":self.profile.source_sha256,
                "tasks_sha256":self.profile.task_sha256,"payload_sha256":row["payload_sha256"],
                "validator_id":p.id,"provider":p.provider.id,"model":p.model.name,
                "request_sha256":row["request_sha256"]}
            views[row["request_sha256"]]=ReceiptIdentity(identity,p,primary,tuple(sorted(ids)))
            attempts.append({"identity":identity,"reserved_tokens":row["reserved_tokens"]})
        return views,sorted(attempts,key=lambda a:a["identity"]["request_sha256"])

    def validate_identity(self, i):
        require(i["protocol"] == self.profile.protocol_id and i["scope"] in ("synthetic", self.profile.scope),
                "journal_scope")
        p = self.historical_validators().get(i["validator_id"])
        require(p is not None and (i["provider"], i["model"]) == (p.provider.id, p.model.name),
                "journal_model")
        for k in ("source_sha256", "tasks_sha256"):
            require(isinstance(i[k], str) and (bool(HEX.fullmatch(i[k]))
                    if i["scope"] == self.profile.scope else i[k] == ""), "journal_digest")
