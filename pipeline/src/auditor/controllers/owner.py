"""Public owner commands; all lifecycle decisions belong to the application service."""

from auditor.auditor_composition import compose_owner
from auditor.auditor_utils import require
from auditor.experiment import ExperimentService
from auditor.models.context import ExecutionContext


class OwnerController:
    def __init__(self, store, *, experiment=None, context=None):
        require(type(context) is ExecutionContext, "execution_context_missing")
        require(type(experiment) is ExperimentService, "execution_experiment_missing")
        self._service = compose_owner(store, context=context, experiment=experiment)

    @property
    def store(self):
        return self._service.store

    @property
    def context(self):
        return self._service.context

    def reserve(self, approval, *, expected_head, publication_approved=False):
        return self._service.reserve(
            approval, expected_head=expected_head, publication_approved=publication_approved
        )

    def activate(self, approval, *, expected_head, publication_approved=False):
        return self._service.activate(
            approval, expected_head=expected_head, publication_approved=publication_approved
        )

    def claim(
        self, plan, *, expected_head, event, activation_sha, run, job, publication_approved=False
    ):
        return self._service.claim(
            plan,
            expected_head=expected_head,
            event=event,
            activation_sha=activation_sha,
            run=run,
            job=job,
            publication_approved=publication_approved,
        )

    def close(self, *, expected_head, reason, run=None, job=None, publication_approved=False):
        return self._service.close(
            expected_head=expected_head,
            reason=reason,
            run=run,
            job=job,
            publication_approved=publication_approved,
        )

    def finalize(self, *, expected_head, run, job, read_job_logs, publication_approved=False):
        return self._service.finalize(
            expected_head=expected_head,
            run=run,
            job=job,
            read_job_logs=read_job_logs,
            publication_approved=publication_approved,
        )

    def finalize_inventory(self, *, expected_head, approval=None, publication_approved=False):
        return self._service.finalize_inventory(
            expected_head=expected_head,
            approval=approval,
            publication_approved=publication_approved,
        )
