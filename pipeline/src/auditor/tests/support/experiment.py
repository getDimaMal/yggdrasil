"""Explicit, immutable historical experiment fixture for offline tests only."""
from functools import partial
from auditor.controllers.composition import historical_experiment
from auditor.config.loaders import (BASE, PROTOCOL, EVIDENCE,
    VALIDATOR_CONFIG as HISTORICAL_CONFIG, VALIDATOR_CONFIG_BLOB as HISTORICAL_CONFIG_BLOB)
from auditor.protocols.wa_va_multi_agent_v1 import render_payload
from auditor.adapters.sources import stream_frozen_source, verify_node
from auditor.services import planning, execution, publication, authorization
from auditor.services.owner import store_checks

EXPERIMENT = historical_experiment()

historical_validators = EXPERIMENT.historical_validators
pilot_validators = EXPERIMENT.pilot_validators
baseline = EXPERIMENT.baseline
frozen_tasks = EXPERIMENT.frozen_tasks
prepare = EXPERIMENT.prepare
prepare_review = EXPERIMENT.prepare_review
prepare_synthetic = EXPERIMENT.prepare_synthetic
normalize = EXPERIMENT.normalize
compare = EXPERIMENT.compare
validate_identity = partial(planning.validate_identity, experiment=EXPERIMENT)
load_frozen_preparation = EXPERIMENT.load_frozen_preparation
verify_reconstruction = EXPERIMENT.verify_reconstruction
frozen_receipt_views = EXPERIMENT.frozen_receipt_views

RESERVED_TOKENS = EXPERIMENT.profile.policy.reserved_tokens
SPACING_SECONDS = EXPERIMENT.profile.policy.spacing_seconds

make_plan = partial(planning.make_plan, experiment=EXPERIMENT)
candidate_plan = partial(planning.candidate_plan, experiment=EXPERIMENT)
reserve_batch = partial(planning.reserve_batch, experiment=EXPERIMENT)
verify_extension = partial(planning.verify_extension, experiment=EXPERIMENT)
append_validated_plan = partial(planning.append_validated_plan, experiment=EXPERIMENT)
claim_batch = partial(planning.claim_batch, experiment=EXPERIMENT)
def reconstruct(*, groq_pilot=False):
    return planning.reconstruct(experiment=EXPERIMENT, source_stream=stream_frozen_source,
        verify_node=verify_node, include_new=groq_pilot)
exact_plan = partial(execution.exact_plan, experiment=EXPERIMENT)
_run_batch = partial(execution._run_batch, experiment=EXPERIMENT)
_validate_bundle = partial(publication._validate_bundle, experiment=EXPERIMENT)
validate_frozen_offline_bundle = partial(publication.validate_frozen_offline_bundle, experiment=EXPERIMENT)
validate_live_bundle = partial(publication.validate_live_bundle, experiment=EXPERIMENT)
receipt_lines = partial(publication.receipt_lines, experiment=EXPERIMENT)
LIVE_SCHEMA = publication.LIVE_SCHEMA
candidate_claim = partial(authorization.candidate_claim, experiment=EXPERIMENT)
PILOT_STORE_CHECKS = store_checks(EXPERIMENT)
