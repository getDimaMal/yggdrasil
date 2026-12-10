"""Offline-only fixtures for the explicit deployment interfaces."""
from dataclasses import replace
from functools import partial
from auditor.services import authorization, publication
from auditor.adapters import github
from auditor.services.authorization import SCHEMA, activation_config, activation_message, candidate_claim
from auditor.config.historical import load_historical_identity
from auditor.services.owner import PILOT_STORE_CHECKS, pilot_store as configured_store
from auditor.models.storage import StoreConfiguration
from auditor.config.storage import load_storage_configuration
from auditor.storages.store import GitReservationStore, FILE

IDENTITY = load_historical_identity()
REPOSITORY, BRANCH, ACTOR = IDENTITY.repository, IDENTITY.ref, IDENTITY.actor
WORKFLOW, JOB, FILE_ACTIVATION = IDENTITY.workflow, IDENTITY.job_key, IDENTITY.activation_path
WORKFLOW_ID, WORKFLOW_NAME, JOB_NAME = IDENTITY.workflow_id, IDENTITY.workflow_name, IDENTITY.job_name
STORAGE = load_storage_configuration()
REMOTE, REF, GENESIS = STORAGE.remote, STORAGE.ref, STORAGE.genesis
PROBE_REF = "refs/heads/feature/ai-auditor/reservation-journal-probe-ygg-046"

validate_gate = partial(authorization.validate_gate, identity=IDENTITY)
verify_context = partial(github.verify_context, identity=IDENTITY)
verify_activation = partial(authorization.verify_activation, identity=IDENTITY)
verify_claim_readback = partial(authorization.verify_claim_readback, identity=IDENTITY)
plan_from_approval = partial(authorization.plan_from_approval, identity=IDENTITY)
observe_workflow = partial(github.observe_workflow, identity=IDENTITY)
attach_observed_receipt = partial(publication.attach_observed_receipt, identity=IDENTITY)
candidate_publication = partial(publication.candidate_publication, identity=IDENTITY)


def pilot_store(*, remote=REMOTE, genesis=GENESIS, probe=False):
    if probe:
        return GitReservationStore(checks=PILOT_STORE_CHECKS,
            configuration=replace(STORAGE, ref=PROBE_REF, read_only=True))
    if remote == REMOTE:
        return configured_store(configuration=STORAGE)
    return GitReservationStore(checks=replace(PILOT_STORE_CHECKS, gate=validate_gate),
        configuration=StoreConfiguration(remote, REF, genesis))
