"""Offline candidate validation using synthetic inputs only."""

import json
import tempfile
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

import pytest
from core.files import FileService
from features.auditor import ExperimentInventoryService
from features.auditor.auditor_utils import ValidationError, digest, encode
from features.auditor.models.infrastructure_model import ExecutionTrust
from features.auditor.tests.fixtures import IDENTITY, RUNTIME
from features.auditor.tests.profile_fixture import ProfileFixture
from validate_alignment import validate


@pytest.fixture
def candidate():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        owner = "data/studies/example/experiments/offline-profile-fixture"
        fixture = ProfileFixture(root, task_count=4, directory=owner)
        profile = fixture.experiment.profile
        workflow = root / IDENTITY.workflow_path
        workflow.parent.mkdir(parents=True)
        workflow.write_text("name: Fixture workflow\n")
        raw = encode(
            {
                "schema": "experiment-infrastructure",
                "version": 3,
                "profile_blob": profile.profile_blob,
                "workflow": asdict(IDENTITY),
                "journal": {"experiment_directory": owner, "git_timeout_seconds": 45},
                "runtime": asdict(RUNTIME),
            }
        )
        path = root / owner / "infrastructure.json"
        path.write_bytes(raw)
        trust = ExecutionTrust(
            path, digest(raw), profile.profile_blob, profile.validators[0].provider.credential_ref
        )
        yield root, owner, trust


def validate_candidate(root, trust):
    return validate(repository_root=root, deployment=trust, reviewed_revision="b" * 64)


def test_reports_metadata_without_journal_access_or_authority(candidate):
    root, _, trust = candidate
    with patch(
        "features.auditor.journal.journal_storage.JournalStorage._run_git",
        side_effect=AssertionError("journal access"),
    ):
        result = validate_candidate(root, trust)
    assert result["task_count"] == 4
    assert result["request_count"] == 12
    assert result["workflow_id"] == IDENTITY.workflow_id
    assert result["provider_calls"] == 0
    assert result["production_journal_writes"] == 0
    assert result["execution_authorized"] is False


def test_rejects_mismatched_pin(candidate):
    root, _, trust = candidate
    with pytest.raises(ValidationError, match="infrastructure_digest"):
        validate_candidate(root, replace(trust, infrastructure_sha256="0" * 64))


def test_active_inputs_may_use_registered_shared_paths_only(candidate):
    root, owner, trust = candidate
    path = root / owner / "profile.json"
    doc = json.loads(path.read_bytes())
    shared = "data/studies/example/experiments/registered/protocol.json"
    target = root / shared
    target.parent.mkdir(parents=True)
    target.write_bytes((root / doc["inputs"]["protocol"]["path"]).read_bytes())
    doc["inputs"]["protocol"]["path"] = shared
    profile = encode(doc)
    path.write_bytes(profile)
    pin = digest(b"blob " + str(len(profile)).encode() + b"\0" + profile)
    infra = json.loads(trust.infrastructure_path.read_bytes())
    infra["profile_blob"] = pin
    raw = encode(infra)
    trust.infrastructure_path.write_bytes(raw)
    trust = replace(trust, profile_blob=pin, infrastructure_sha256=digest(raw))
    with pytest.raises(ValidationError, match="profile_path"):
        validate_candidate(root, trust)
    ExperimentInventoryService(FileService(root)).finalize_inventory(
        "example",
        "registered",
        {"protocol.json": ("protocol", digest(target.read_bytes()))},
        provenance={"fixture": True},
    )
    assert validate_candidate(root, trust)["request_count"] == 12
    # A registered or finalized owner cannot be admitted as a new candidate.
    (root / owner / "manifest.json").write_text("{}")
    with pytest.raises(ValidationError, match="profile_active_finalized"):
        validate_candidate(root, trust)


def test_rejects_symlinked_active_infrastructure(candidate):
    root, _, trust = candidate
    path = trust.infrastructure_path
    other = root / "other.json"
    path.rename(other)
    path.symlink_to(other)
    with pytest.raises(ValidationError, match="execution_storage_binding"):
        validate_candidate(root, trust)


def test_requires_workflow_and_no_activation(candidate):
    root, _, trust = candidate
    activation = root / IDENTITY.activation_path
    activation.parent.mkdir(parents=True, exist_ok=True)
    activation.write_text("{}")
    with pytest.raises(ValidationError, match="candidate_activation"):
        validate_candidate(root, trust)
    activation.unlink()
    (root / IDENTITY.workflow_path).unlink()
    with pytest.raises(ValidationError, match="candidate_workflow"):
        validate_candidate(root, trust)
