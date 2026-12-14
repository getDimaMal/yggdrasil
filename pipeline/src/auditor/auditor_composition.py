"""Compose Auditor services and independently reviewed experiment inputs."""

from dataclasses import dataclass
from functools import partial
from pathlib import Path

from features.inventory import (
    MAX_ARTIFACT_BYTES,
    DataInventoryService,
    ExperimentInventoryService,
    parse_json,
)

from auditor import journal
from auditor.auditor_utils import HEX, ValidationError, digest, require, utc
from auditor.execution import (
    GitHubAdapter,
    PublicationService,
    admit_activation,
    run,
    verify_runner_context,
)
from auditor.experiment import (
    MAX_CONFIG_BYTES,
    ExperimentAuthorizationService,
    ExperimentManifestService,
    ExperimentPlanningService,
    ExperimentService,
    require_profile_storage,
    require_reviewed_profile,
)
from auditor.journal import JournalChecks, JournalStorage, index_state, is_terminal
from auditor.models.context import ExecutionContext, ExecutionTrust
from auditor.models.infrastructure import WorkflowIdentity
from auditor.models.receipts import RESULT_SCHEMA
from auditor.owner_service import OwnerService


def compose_planning(experiment):
    return ExperimentPlanningService(experiment, journal)


def compose_github():
    return GitHubAdapter(journal)


def compose_publication():
    return PublicationService(compose_github().verify_observation_continuity)


def compose_experiment_services(experiment, *, github=None):
    planning = compose_planning(experiment)
    github = compose_github() if github is None else github
    authorization = ExperimentAuthorizationService(
        planning,
        validate_observation=github.validate_observation,
        verify_runner_context=verify_runner_context,
    )
    return planning, authorization


def compose_authorization(experiment):
    return compose_experiment_services(experiment)[1]


@dataclass(frozen=True)
class _ResultCheck:
    experiment: ExperimentService
    identity: WorkflowIdentity | None = None

    def __call__(self, bundle, batch, claim_commit):
        require(
            isinstance(bundle, dict)
            and bundle.get("schema") == RESULT_SCHEMA
            and bundle.get("mode") == "live",
            "result_schema",
        )
        require(type(self.identity) is WorkflowIdentity, "execution_identity_missing")
        return compose_publication().validate_live_bundle(
            bundle, batch, claim_commit, identity=self.identity, experiment=self.experiment
        )


@dataclass(frozen=True)
class _IdentityCheck:
    experiment: ExperimentService

    def __call__(self, identity):
        return compose_planning(self.experiment).validate_identity(identity)


@dataclass(frozen=True)
class _ActivationCheck:
    experiment: ExperimentService
    identity: WorkflowIdentity

    def __call__(self, config, reservation, batch):
        return compose_authorization(self.experiment).validate_activation_record(
            config, reservation, batch, identity=self.identity
        )


def _finalize_inventory(root, study, experiment, artifacts, *, provenance):
    inventory = ExperimentInventoryService(DataInventoryService(root))
    inventory.finalize_inventory(study, experiment, artifacts, provenance=provenance)


def journal_checks(experiment, identity=None):
    """Bind immutable, explicitly selected verification dependencies."""
    require(type(identity) is WorkflowIdentity, "execution_identity_missing")
    return JournalChecks(
        _IdentityCheck(experiment),
        _ResultCheck(experiment, identity),
        _ActivationCheck(experiment, identity),
        _finalize_inventory,
        MAX_ARTIFACT_BYTES,
    )


def compose_journal(*, experiment, context=None):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require_profile_storage(context.journal, experiment)
    identity, journal, runtime = ExperimentManifestService.load_infrastructure(
        context.deployment, reviewed_revision=context.reviewed_revision
    )
    require(context.journal == journal, "execution_storage_binding")
    require(context.identity == identity, "execution_workflow_binding")
    require(context.runtime == runtime, "execution_runtime_binding")
    require_reviewed_profile(experiment, context.deployment)
    return JournalStorage(
        checks=journal_checks(experiment, context.identity), configuration=journal
    )


def compose_owner(store, *, experiment, context):
    require(type(context) is ExecutionContext, "execution_context_missing")
    require(type(experiment) is ExperimentService, "execution_experiment_missing")
    github = compose_github()
    planning, authorization = compose_experiment_services(experiment, github=github)
    return OwnerService(
        store,
        experiment=experiment,
        context=context,
        planning=planning,
        authorization=authorization,
        expected_checks=journal_checks(experiment, context.identity),
        github=github,
        publication=PublicationService(github.verify_observation_continuity),
    )


def compose_admission(experiment):
    return partial(
        admit_activation,
        experiment=experiment,
        authorization=compose_authorization(experiment),
        compose_store=compose_journal,
        max_config_bytes=MAX_CONFIG_BYTES,
    )


def compose_runner(experiment):
    planning, authorization = compose_experiment_services(experiment)
    return partial(
        run,
        experiment=experiment,
        planning=planning,
        authorization=authorization,
        compose_store=compose_journal,
        max_config_bytes=MAX_CONFIG_BYTES,
        review_profile=require_reviewed_profile,
    )


def compose_experiment(
    *, profile_path, expected_blob, repository_root, method, active_directory=None
):
    """Read independently reviewed inputs; composition grants no live authority."""
    try:
        inventory = DataInventoryService(Path(repository_root).resolve())
    except (OSError, ValueError, TypeError, RuntimeError):
        raise ValidationError("profile_schema") from None

    profile = ExperimentManifestService(inventory).load_profile(
        profile_path, expected_blob=expected_blob, active_directory=active_directory
    )
    return ExperimentService(profile, method)


def compose_context(*, deployment, reviewed_revision):
    """Resolve the independently reviewed infrastructure for one code revision."""
    identity, journal, runtime = ExperimentManifestService.load_infrastructure(
        deployment, reviewed_revision=reviewed_revision
    )
    return ExecutionContext(identity, journal, reviewed_revision, deployment, runtime)


def compose_active_experiment(*, repository_root, deployment, reviewed_revision, method):
    """Admit only the independently pinned, unfinalized owning directory."""
    root = Path(repository_root).resolve()
    try:
        path = deployment.infrastructure_path.relative_to(root).as_posix()
        require(
            DataInventoryService(root).resolve_path(path, index={path: path}).is_file(),
            "execution_storage_binding",
        )
    except (OSError, ValueError, AttributeError) as exc:
        raise ValidationError("execution_storage_binding") from exc
    context = compose_context(deployment=deployment, reviewed_revision=reviewed_revision)
    owner = context.journal.experiment_directory
    require(
        deployment.infrastructure_path == root / owner / "infrastructure.json",
        "execution_storage_binding",
    )
    experiment = compose_experiment(
        profile_path=owner + "/profile.json",
        expected_blob=deployment.profile_blob,
        repository_root=root,
        method=method,
        active_directory=owner,
    )
    return experiment, context


def verify_finalized_experiment(root, manifest_path, *, method):
    """
    Check persisted evidence without Git history or independent live trust.

    Inventory pins are evidence, not authorization. Original commit identities
    are retained for provenance; this function cannot authenticate deleted refs.
    """
    root = Path(root).resolve()
    doc = ExperimentInventoryService(DataInventoryService(root)).verify_inventory(manifest_path)
    owner = manifest_path.rsplit("/", 1)[0]
    provenance = doc.get("provenance")
    require(
        isinstance(provenance, dict)
        and set(provenance)
        == {
            "reviewed_revision",
            "reservation_commit",
            "activation_sha",
            "terminal_commit",
            "experiment_ref",
            "execution_authorized",
        }
        and provenance["execution_authorized"] is False,
        "finalized_provenance",
    )
    commits = [
        provenance[k] for k in ("reviewed_revision", "reservation_commit", "terminal_commit")
    ]
    if provenance["activation_sha"] is not None:
        commits.append(provenance["activation_sha"])
    require(
        all(isinstance(sha, str) and HEX.fullmatch(sha) for sha in commits)
        and len(set(commits)) == len(commits),
        "finalized_provenance",
    )
    roles = {}
    for row in doc["artifacts"]:
        roles.setdefault(row["role"], []).append(row)
    require(
        set(roles)
        <= {
            "profile",
            "infrastructure",
            "journal-state",
            "authorization",
            "result",
            "frozen-input",
        },
        "finalized_inventory",
    )

    def artifact(role, name):
        rows = roles.get(role, [])
        require(len(rows) == 1 and rows[0]["path"] == owner + "/" + name, "finalized_inventory")
        return (root / rows[0]["path"]).read_bytes(), rows[0]

    _, profile_row = artifact("profile", "profile.json")
    experiment = compose_experiment(
        profile_path=profile_row["path"],
        expected_blob=profile_row["git_blob_sha256"],
        repository_root=root,
        method=method,
    )
    raw, infra = artifact("infrastructure", "infrastructure.json")
    trust = ExecutionTrust(
        root / infra["path"],
        digest(raw),
        experiment.profile.profile_blob,
        experiment.profile.validators[0].provider.credential_ref,
    )
    identity, configuration, _ = ExperimentManifestService.load_infrastructure(
        trust, reviewed_revision=provenance["reviewed_revision"]
    )
    require(
        configuration.experiment_directory == owner
        and experiment.profile.experiment_id == owner.rsplit("/", 1)[-1]
        and identity.ref == provenance["experiment_ref"],
        "finalized_provenance",
    )
    state = parse_json(artifact("journal-state", "reservations.json")[0])
    index_state(state, identity_check=experiment.validate_identity)
    require(len(state["batches"]) == 1 and is_terminal(state["batches"][0]), "finalized_terminal")
    batch = state["batches"][0]
    require(batch["revision"] == provenance["reviewed_revision"], "finalized_provenance")
    authorization = artifact("authorization", "authorization.json")[0]
    compose_authorization(experiment).validate_activation_record(
        authorization, provenance["reservation_commit"], batch, identity=identity
    )
    github = compose_github()
    if "claim" in batch:
        claim = batch["claim"]
        require(
            claim["activation_sha"] == provenance["activation_sha"]
            and claim["reservation_commit"] == provenance["reservation_commit"],
            "finalized_claim",
        )
        github.validate_observation(
            claim.get("observation"),
            run_id=claim["run_id"],
            activation_sha=claim["activation_sha"],
            phase="claim",
            identity=identity,
        )
        if "observation" in batch.get("closure", {}):
            github.verify_observation_continuity(
                claim, batch["closure"]["observation"], identity=identity, phase="close"
            )
    if "result" in batch:
        pointer = batch["result"]
        data, _ = artifact("result", "result-" + pointer["bundle_sha256"] + ".json")
        bundle = parse_json(data)
        require(
            digest(data) == pointer["bundle_sha256"]
            and pointer["claim_commit"] not in commits
            and compose_publication().validate_live_bundle(
                bundle, batch, pointer["claim_commit"], experiment=experiment, identity=identity
            )
            == pointer["totals"]
            and all(
                row["finished_at"] is None or utc(row["finished_at"]) <= utc(pointer["recorded_at"])
                for row in bundle["ledger"]
            ),
            "finalized_result",
        )
    else:
        require("result" not in roles, "finalized_inventory")
    return doc
