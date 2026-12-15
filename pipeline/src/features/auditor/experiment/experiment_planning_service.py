"""Plan assembly and durable reservation validation for an explicitly selected experiment."""

from ..auditor_utils import HEX, ID, encode, positive, require, utc
from ..models.experiment_model import MAX_BATCH_REQUESTS
from ..models.wire_protocol import REQUEST_LIMIT


class ExperimentPlanningService:
    def __init__(self, experiment, journal):
        self.experiment = experiment
        self._journal = journal

    @property
    def plan_schema(self):
        return self._journal.BATCH_PLAN_SCHEMA

    @property
    def plan_version(self):
        return self._journal.BATCH_PLAN_VERSION

    # Bind journal identities to the explicitly selected experiment contract.
    def validate_identity(self, identity):
        self._journal.validate_identity_shape(identity)
        self.experiment.validate_identity(identity)

    def validate_plan_schema(self, plan):
        return self._journal.validate_batch_plan_schema(plan)

    def index_state(self, state):
        return self._journal.index_state(state, identity_check=self.experiment.validate_identity)

    def append_validated_plan(self, previous, plan, *, now=None):
        return self._journal.append_validated_plan(
            previous, plan, identity_check=self.experiment.validate_identity, now=now
        )

    def claim_batch(self, previous, *, binding, nonce, now=None, observation=None):
        return self._journal.claim_batch(
            previous,
            binding=binding,
            nonce=nonce,
            identity_check=self.experiment.validate_identity,
            now=now,
            observation=observation,
        )

    def verify_transition(self, previous, candidate, *, previous_commit=None):
        return self._journal.verify_transition(
            previous,
            candidate,
            identity_check=self.experiment.validate_identity,
            previous_commit=previous_commit,
        )

    def build_plan(
        self,
        *,
        activation_id,
        approval_ref,
        revision,
        expires_at,
        prepared,
        reservations,
        provider_budgets,
        rights_ref,
        paid_budget=0,
    ):
        """
        Build a manifest to be reviewed by the owner before any execution.

        reservations maps request hashes to conservative reviewed token bounds.
        provider_budgets are remaining ALLOCATED batch budgets, not provider quotas.
        """
        require(
            all(
                isinstance(v, str) and ID.fullmatch(v)
                for v in (activation_id, approval_ref, rights_ref)
            ),
            "approval_metadata",
        )
        require(isinstance(revision, str) and HEX.fullmatch(revision), "revision")
        require(type(paid_budget) is int and paid_budget == 0, "paid_budget")
        expiry = utc(expires_at).isoformat()
        require(0 < len(prepared) <= MAX_BATCH_REQUESTS, "batch_size")
        attempts = []
        seen = set()
        totals = {}
        scope = prepared[0].scope
        profile = self.experiment.profile
        for p in prepared:
            require(p.scope == scope and scope in ("synthetic", profile.scope), "mixed_scope")
            require(
                p.validator == self.experiment.get_validators().get(p.validator.id),
                "validator_configuration",
            )
            request_limit = min(REQUEST_LIMIT, profile.policy.max_request_bytes)
            require(0 < len(p.body) <= request_limit, "request_size")
            identity = p.identity
            key = (p.task_id, p.validator.id)
            require(key not in seen, "duplicate_task_validator")
            seen.add(key)
            request_hash = identity["request_sha256"]
            token_bound = reservations.get(request_hash)
            # Caller must review input token estimate incl. provider framing.
            # Byte count + output cap is a deliberately conservative local floor,
            # not a guarantee of provider tokenizer accounting.
            minimum_tokens = len(p.body) + p.validator.max_output_tokens
            require(positive(token_bound) and token_bound >= minimum_tokens, "token_reservation")
            attempts.append({"identity": identity, "reserved_tokens": token_bound})
            counter = totals.setdefault(p.validator.provider.id, {"requests": 0, "tokens": 0})
            counter["requests"] += 1
            counter["tokens"] += token_bound
        request_hashes = {a["identity"]["request_sha256"] for a in attempts}
        require(set(reservations) == request_hashes, "reservation_set")
        require(set(provider_budgets) == set(totals), "provider_budget_set")
        for name, total in totals.items():
            cap = provider_budgets[name]
            require(
                isinstance(cap, dict)
                and set(cap) == {"requests", "tokens"}
                and all(positive(n) for n in cap.values()),
                "invalid_budget",
            )
            require(all(total[k] <= cap[k] for k in total), "provider_budget")
        if scope == "synthetic":
            require(
                len({a["identity"]["validator_id"] for a in attempts}) == len(attempts),
                "synthetic_repeat",
            )
        return {
            "schema": self._journal.BATCH_PLAN_SCHEMA,
            "version": self._journal.BATCH_PLAN_VERSION,
            "activation_id": activation_id,
            "approval_ref": approval_ref,
            "rights_ref": rights_ref,
            "revision": revision,
            "expires_at": expiry,
            "paid_budget": 0,
            "scope": scope,
            "provider_budgets": provider_budgets,
            "attempts": sorted(attempts, key=lambda a: a["identity"]["request_sha256"]),
        }

    def build_experiment_plan(
        self, prepared, *, activation_id, approval_ref, revision, expires_at, rights_ref
    ):
        prepared = tuple(prepared)
        reservations = self.experiment.build_reservations(prepared)
        policy = self.experiment.profile.policy
        return self.build_plan(
            activation_id=activation_id,
            approval_ref=approval_ref,
            revision=revision,
            expires_at=expires_at,
            prepared=prepared,
            reservations=reservations,
            provider_budgets={
                policy.provider_id: {
                    "requests": policy.max_requests,
                    "tokens": policy.reserved_tokens,
                }
            },
            rights_ref=rights_ref,
            paid_budget=policy.paid_budget,
        )

    def reserve_batch(self, previous, approved_plan, prepared, *, now=None):
        """
        Construct an append-only replacement; caller MUST atomically publish it.

        All attempts are held before launch, even if the job crashes or never
        starts. No implicit refund, reset, expiry-based release or retry.
        """
        plan = approved_plan
        # Rebuild rather than trusting externally supplied costs or identities.
        expected = self.build_plan(
            activation_id=plan["activation_id"],
            approval_ref=plan["approval_ref"],
            revision=plan["revision"],
            expires_at=plan["expires_at"],
            prepared=prepared,
            reservations={
                a["identity"]["request_sha256"]: a["reserved_tokens"] for a in plan["attempts"]
            },
            provider_budgets=plan["provider_budgets"],
            rights_ref=plan["rights_ref"],
            paid_budget=plan["paid_budget"],
        )
        require(encode(expected) == encode(plan), "plan_binding")
        return self.append_validated_plan(previous, plan, now=now)
