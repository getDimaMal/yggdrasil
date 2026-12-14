import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from features.auditor.auditor_utils import ValidationError, digest
from features.auditor.experiment import ExperimentManifestService
from features.auditor.experiment.experiment_manifest_service import _resolve_validators
from features.auditor.tests.fixtures import (
    DEPLOYMENT,
    EXPERIMENT,
    IDENTITY,
    PROFILE_BLOB,
    PROFILE_PATH,
    PROTOCOL,
    RUNTIME,
    STORAGE,
    profile_checkout,
    profile_document,
)
from features.inventory import DataInventoryService


class TestLoadInfrastructure(unittest.TestCase):
    def test_requires_independent_pin(self):
        self.assertEqual(
            ExperimentManifestService.load_infrastructure(DEPLOYMENT, reviewed_revision="a" * 64),
            (IDENTITY, STORAGE, RUNTIME),
        )
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "infrastructure.json"
            path.write_bytes(DEPLOYMENT.infrastructure_path.read_bytes() + b" ")
            with self.assertRaisesRegex(ValidationError, "infrastructure_digest"):
                ExperimentManifestService.load_infrastructure(
                    replace(DEPLOYMENT, infrastructure_path=path)
                )

    def test_rejects_retired_infrastructure_version(self):
        from pipeline_composition import compose_context

        doc = json.loads(DEPLOYMENT.infrastructure_path.read_bytes())
        doc["version"] = 2
        doc["journal"] = {
            "remote": STORAGE.remote,
            "ref": "refs/heads/old-journal",
            "genesis": "b" * 64,
            "git_timeout_seconds": 45,
        }
        with tempfile.TemporaryDirectory() as d:
            raw = json.dumps(doc).encode()
            path = Path(d) / "infrastructure.json"
            path.write_bytes(raw)
            trust = replace(DEPLOYMENT, infrastructure_path=path, infrastructure_sha256=digest(raw))
            with self.assertRaisesRegex(ValidationError, "infrastructure_schema"):
                compose_context(deployment=trust, reviewed_revision="a" * 64)

    def test_binds_profile_and_runtime_policy(self):
        doc = json.loads(DEPLOYMENT.infrastructure_path.read_bytes())
        for changes, error in (
            ({"profile_blob": "0" * 64}, "infrastructure_profile"),
            ({"version": True}, "infrastructure_schema"),
            ({"version": 1}, "infrastructure_schema"),
            ({"version": 4}, "infrastructure_schema"),
            ({"storage": doc["journal"]}, "infrastructure_schema"),
            ({"runtime": {}}, "infrastructure_schema"),
            (
                {"runtime": dict(doc["runtime"], checkout_git_timeout_seconds=31)},
                "runtime_git_timeout",
            ),
            (
                {"runtime": dict(doc["runtime"], checkout_git_timeout_seconds=True)},
                "runtime_git_timeout",
            ),
            ({"journal": dict(doc["journal"], git_timeout_seconds=46)}, "store_git_timeout"),
            ({"journal": dict(doc["journal"], git_timeout_seconds=0)}, "store_git_timeout"),
            (
                {
                    "runtime": dict(
                        doc["runtime"],
                        transport={"connect_timeout_seconds": 11, "request_timeout_seconds": 60},
                    )
                },
                "runtime_transport_policy",
            ),
            (
                {
                    "runtime": dict(
                        doc["runtime"],
                        transport={"connect_timeout_seconds": 5, "request_timeout_seconds": 4},
                    )
                },
                "runtime_transport_policy",
            ),
            (
                {
                    "runtime": dict(
                        doc["runtime"],
                        transport={"connect_timeout_seconds": 5, "request_timeout_seconds": 61},
                    )
                },
                "runtime_transport_policy",
            ),
            (
                {"runtime": dict(doc["runtime"], claim_wait_seconds=151, claim_poll_seconds=3)},
                "runtime_claim_policy",
            ),
            (
                {"runtime": dict(doc["runtime"], claim_wait_seconds=5, claim_poll_seconds=6)},
                "runtime_claim_policy",
            ),
            (
                {"runtime": dict(doc["runtime"], claim_wait_seconds=True, claim_poll_seconds=1)},
                "runtime_claim_policy",
            ),
            (
                {"runtime": dict(doc["runtime"], claim_wait_seconds=5, claim_poll_seconds=0)},
                "runtime_claim_policy",
            ),
            ({"journal": dict(doc["journal"], ref=IDENTITY.ref)}, "infrastructure_schema"),
            (
                {"journal": dict(doc["journal"], remote="https://github.com/other/repo.git")},
                "infrastructure_schema",
            ),
            (
                {"journal": dict(doc["journal"], profile_blob=DEPLOYMENT.profile_blob)},
                "infrastructure_schema",
            ),
        ):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as d:
                path = Path(d) / "infrastructure.json"
                raw = json.dumps(dict(doc, **changes)).encode()
                path.write_bytes(raw)
                with self.assertRaisesRegex(ValidationError, error):
                    ExperimentManifestService.load_infrastructure(
                        replace(
                            DEPLOYMENT, infrastructure_path=path, infrastructure_sha256=digest(raw)
                        ),
                        reviewed_revision="a" * 64,
                    )


class TestSingleBranchInfrastructure(unittest.TestCase):
    def setUp(self):
        from dataclasses import asdict

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "infrastructure.json"
        self.owner = "data/studies/example/experiments/" + EXPERIMENT.profile.experiment_id
        self.identity = IDENTITY
        self.doc = {
            "schema": "experiment-infrastructure",
            "version": 3,
            "profile_blob": PROFILE_BLOB,
            "workflow": asdict(self.identity),
            "journal": {"experiment_directory": self.owner, "git_timeout_seconds": 45},
            "runtime": asdict(RUNTIME),
        }

    def trust(self, doc=None):
        raw = json.dumps(self.doc if doc is None else doc).encode()
        self.path.write_bytes(raw)
        return replace(DEPLOYMENT, infrastructure_path=self.path, infrastructure_sha256=digest(raw))

    def test_derives_single_ref_and_genesis_from_independent_revision(self):
        from pipeline_composition import compose_context
        from pipeline_composition import compose_journal

        trust = self.trust()
        context = compose_context(deployment=trust, reviewed_revision="f" * 64)
        self.assertEqual(context.identity, self.identity)
        self.assertEqual(context.journal.ref, self.identity.ref)
        self.assertEqual(context.journal.genesis, "f" * 64)
        self.assertEqual(context.journal.experiment_directory, self.owner)
        self.assertEqual(context.journal.infrastructure_sha256, trust.infrastructure_sha256)
        self.assertEqual(context.journal.activation_path, self.identity.activation_path)
        store = compose_journal(context=context, experiment=EXPERIMENT)
        self.assertEqual(store.configuration, context.journal)
        with self.assertRaisesRegex(ValidationError, "execution_storage_revision"):
            replace(context, reviewed_revision="b" * 64)

    def test_does_not_infer_reviewed_revision_from_document(self):
        with self.assertRaisesRegex(ValidationError, "execution_revision"):
            ExperimentManifestService.load_infrastructure(self.trust())
        for key in ("genesis", "ref", "remote"):
            doc = dict(self.doc, journal=dict(self.doc["journal"], **{key: "x"}))
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(ValidationError, "infrastructure_schema"),
            ):
                ExperimentManifestService.load_infrastructure(
                    self.trust(doc), reviewed_revision="a" * 64
                )

    def test_rejects_non_experiment_ref_and_unbound_activation(self):
        for changes in (
            {"ref": "refs/heads/dev"},
            {"ref": "refs/heads/experiment/nested/name"},
            {"ref": "refs/heads/experiment/different-id"},
            {"activation_path": "pipeline/other.json"},
        ):
            doc = dict(self.doc, workflow=dict(self.doc["workflow"], **changes))
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                ExperimentManifestService.load_infrastructure(
                    self.trust(doc), reviewed_revision="a" * 64
                )


class TestLoadProfile(unittest.TestCase):
    def _setup_current_profile(self):
        from pathlib import Path

        from features.auditor.tests.profile_fixture import ProfileFixture

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.fixture = ProfileFixture(self.root)
        self.entry = self.fixture.entry
        self.experiment = self.fixture.experiment
        self.profile = self.experiment.profile

    def test_registered_aliases_preserve_independent_profile_and_input_pins(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            manifest_service = ExperimentManifestService(DataInventoryService(root))
            document = profile_document()
            paths = [PROFILE_PATH, *[ref["path"] for ref in document["inputs"].values()]]
            records = []
            for old in paths:
                current = "data/studies/example/experiments/example/" + Path(old).name
                target = root / current
                target.parent.mkdir(parents=True, exist_ok=True)
                (root / old).rename(target)
                records.append({"path": current, "previous_paths": [old]})
            manifest = {"schema": "experiment-inventory", "version": 1, "artifacts": records}
            (root / "data/studies/example/experiments/example/manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            current = records[0]["path"]
            for path in (PROFILE_PATH, current):
                self.assertEqual(
                    manifest_service.load_profile(path, expected_blob=PROFILE_BLOB),
                    EXPERIMENT.profile,
                )
            profile_path = root / current
            original = profile_path.read_bytes()
            profile_path.write_bytes(original + b" ")
            for path in (PROFILE_PATH, current):
                with self.assertRaisesRegex(ValidationError, "profile_digest"):
                    manifest_service.load_profile(path, expected_blob=PROFILE_BLOB)
            profile_path.write_bytes(original)
            rights_path = (
                root
                / "data/studies/example/experiments/example"
                / Path(document["inputs"]["source_rights"]["path"]).name
            )
            rights_path.write_bytes(rights_path.read_bytes() + b" ")
            with self.assertRaisesRegex(ValidationError, "profile_rights_digest"):
                manifest_service.load_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB)

    def test_rejects_changed_digest_and_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            manifest_service = ExperimentManifestService(DataInventoryService(root))
            path = root / PROFILE_PATH
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            with self.assertRaisesRegex(ValidationError, "profile_digest"):
                manifest_service.load_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB)
            raw = b'{"schema":"experiment-profile","schema":"experiment-profile"}'
            path.write_bytes(raw)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.assertRaisesRegex(ValidationError, "config_duplicate_key"):
                manifest_service.load_profile(PROFILE_PATH, expected_blob=pin)

    def test_rejects_missing_or_modified_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            manifest_service = ExperimentManifestService(DataInventoryService(root))
            protocol = root / profile_document()["inputs"]["protocol"]["path"]
            original = protocol.read_bytes()
            protocol.unlink()
            with self.assertRaisesRegex(ValidationError, "baseline_protocol_digest"):
                manifest_service.load_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB)
            protocol.write_bytes(original)
            rights = root / profile_document()["inputs"]["source_rights"]["path"]
            rights.write_bytes(rights.read_bytes() + b" ")
            with self.assertRaisesRegex(ValidationError, "profile_rights_digest"):
                manifest_service.load_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB)

    def test_rejects_execution_configuration_in_evidence(self):
        for section, changes, error in (
            ("protocol", {"provider": "unreviewed"}, "scientific_protocol_schema"),
            ("protocol", {"protocol_id": "other-method"}, "scientific_protocol_schema"),
            ("protocol", {"version": True}, "scientific_protocol_schema"),
            ("protocol", {"version": 1}, "scientific_protocol_schema"),
            ("protocol", {"version": 3}, "scientific_protocol_schema"),
            ("source_rights", {"execution_authorized": True}, "source_rights_schema"),
            ("source_rights", {"activation": {}}, "source_rights_schema"),
            ("source_rights", {"arbitrary_provider": {}}, "source_rights_schema"),
        ):
            with self.subTest(section=section, changes=changes), tempfile.TemporaryDirectory() as d:
                root = profile_checkout(d)
                manifest_service = ExperimentManifestService(DataInventoryService(root))
                profile_path = root / PROFILE_PATH
                doc = json.loads(profile_path.read_bytes())
                ref = doc["inputs"][section]
                path = root / ref["path"]
                modified = dict(json.loads(path.read_bytes()), **changes)
                raw = json.dumps(modified).encode()
                path.write_bytes(raw)
                ref["git_blob_sha256"] = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
                profile_raw = json.dumps(doc).encode()
                profile_path.write_bytes(profile_raw)
                pin = digest(b"blob " + str(len(profile_raw)).encode() + b"\0" + profile_raw)
                with self.assertRaisesRegex(ValidationError, error):
                    manifest_service.load_profile(PROFILE_PATH, expected_blob=pin)

    def test_requires_independent_profile_pin(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            manifest_service = ExperimentManifestService(DataInventoryService(root))
            path = root / PROFILE_PATH
            doc = json.loads(path.read_bytes())
            changed_policy = json.loads(json.dumps(doc))
            changed_policy["execution_policy"]["spacing_seconds"] += 1
            changed_preparation = json.loads(json.dumps(doc))
            changed_preparation["preparation"]["requests"][0]["reserved_tokens"] += 1
            for section, modified in (
                ("execution_policy", changed_policy),
                ("preparation", changed_preparation),
            ):
                with self.subTest(section=section):
                    path.write_text(json.dumps(modified))
                    with self.assertRaisesRegex(ValidationError, "profile_digest"):
                        manifest_service.load_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB)

    def test_requires_current_schema_and_version(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            manifest_service = ExperimentManifestService(DataInventoryService(root))
            path = root / PROFILE_PATH
            doc = json.loads(path.read_bytes())
            self.assertEqual(doc["schema"], "experiment-profile")
            self.assertEqual(doc["version"], 3)
            for changes in (
                {"schema": "unknown"},
                {"version": 1},
                {"version": 2},
                {"version": 4},
                {"version": True},
                {"version": "1"},
            ):
                raw = json.dumps(dict(doc, **changes)).encode()
                path.write_bytes(raw)
                pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
                with (
                    self.subTest(changes=changes),
                    self.assertRaisesRegex(ValidationError, "profile_schema"),
                ):
                    manifest_service.load_profile(PROFILE_PATH, expected_blob=pin)

    def test_requires_explicit_selection_and_safe_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root = profile_checkout(d)
            manifest_service = ExperimentManifestService(DataInventoryService(root))
            path = root / PROFILE_PATH
            profile = manifest_service.load_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB)
            self.assertEqual(profile, EXPERIMENT.profile)
            doc = json.loads(path.read_bytes())
            doc["experiment_id"] = doc["preparation"]["experiment_id"] = "offline-fixture"
            raw = json.dumps(doc).encode()
            path.write_bytes(raw)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            other = manifest_service.load_profile(PROFILE_PATH, expected_blob=pin)
            self.assertEqual(other.experiment_id, "offline-fixture")
            self.assertEqual(other.selected_tasks_bytes, profile.selected_tasks_bytes)
            doc["inputs"]["tasks"]["path"] = "data/../outside.json"
            raw = json.dumps(doc).encode()
            path.write_bytes(raw)
            pin = digest(b"blob " + str(len(raw)).encode() + b"\0" + raw)
            with self.assertRaisesRegex(ValidationError, "profile_path"):
                manifest_service.load_profile(PROFILE_PATH, expected_blob=pin)

    def test_rejects_external_catalog_and_duplicate_validators(self):
        self._setup_current_profile()
        from features.auditor.tests.profile_fixture import blob

        for changes, error in (
            ({"preparation_schema": "experiment-preparation"}, "profile_schema"),
            (
                {"inputs": dict(self.fixture.document["inputs"], validator_snapshot={})},
                "profile_schema",
            ),
            (
                {"validators": {"cohort": "fixture", "ids": ["validator-a"]}},
                "profile_validator_binding",
            ),
            (
                {
                    "validators": [
                        *self.fixture.document["validators"],
                        self.fixture.document["validators"][0],
                    ]
                },
                "profile_validator_binding",
            ),
        ):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as d:
                from pathlib import Path
                from shutil import copyfile

                root = Path(d)
                manifest_service = ExperimentManifestService(DataInventoryService(root))
                for ref in self.fixture.document["inputs"].values():
                    path = root / ref["path"]
                    path.parent.mkdir(parents=True, exist_ok=True)
                    copyfile(self.root / ref["path"], path)
                raw = json.dumps(dict(self.fixture.document, **changes)).encode()
                (root / self.entry["profile"]).write_bytes(raw)
                with self.assertRaisesRegex(ValidationError, error):
                    manifest_service.load_profile(self.entry["profile"], expected_blob=blob(raw))


class TestResolveValidators(unittest.TestCase):
    def test_requires_one_ordered_validator_set(self):
        def load(doc):
            return _resolve_validators(doc, PROTOCOL, "fixture-provider")

        self.assertEqual(load(profile_document()), EXPERIMENT.profile.validators)
        rows = profile_document()["validators"]
        self.assertEqual(
            load(dict(profile_document(), validators=list(reversed(rows)))),
            tuple(reversed(EXPERIMENT.profile.validators)),
        )
        for invalid in (
            [],
            rows + [rows[0]],
            rows[:-1],
            [dict(rows[0], id="other"), *rows],
            [dict(rows[0], cohort="other"), *rows[1:]],
        ):
            with (
                self.subTest(invalid=invalid),
                self.assertRaisesRegex(ValidationError, "profile_validator_binding"),
            ):
                load(dict(profile_document(), validators=invalid))


def test_profile_reads_use_injected_inventory(tmp_path):
    root = profile_checkout(tmp_path)
    inventory = Mock(spec=DataInventoryService, wraps=DataInventoryService(root))
    manifest_service = ExperimentManifestService(inventory)

    profile = manifest_service.load_profile(PROFILE_PATH, expected_blob=PROFILE_BLOB)

    assert profile == EXPERIMENT.profile
    inventory.resolve_path.assert_any_call(PROFILE_PATH, index=None)
    for reference in profile_document()["inputs"].values():
        inventory.resolve_path.assert_any_call(reference["path"], index=None)
