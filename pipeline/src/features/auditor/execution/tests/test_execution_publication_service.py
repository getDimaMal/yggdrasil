import unittest
from copy import deepcopy
from functools import partial

from features.auditor.auditor_utils import ValidationError, digest, encode
from features.auditor.execution import execution_publication_service as publication
from features.auditor.tests.fixtures import EXPERIMENT, IDENTITY, ExecutionFixture, reviewed_journal
from pipeline_composition import compose_github, compose_planning, compose_publication


class TestBuildPublication(unittest.TestCase):
    def setUp(self):
        self.fixture = ExecutionFixture()
        self.publication = compose_publication()

    def test_binds_authenticated_delivery_and_pointer(self):
        bundle = self.fixture.observe_runner(self.fixture.runner)

        self.assertEqual(bundle, self.fixture.observed())
        self.assertEqual((bundle["schema"], bundle["version"]), ("execution-results", 2))
        self.assertTrue(
            all(
                line.startswith("AUDITOR-LIVE-RECEIPT ")
                for line in publication.encode_runner_receipt(
                    self.fixture.runner,
                    self.fixture.batch,
                    self.fixture.head,
                    experiment=EXPERIMENT,
                )
            )
        )
        totals = self.publication.validate_live_bundle(
            bundle, self.fixture.batch, self.fixture.head, experiment=EXPERIMENT, identity=IDENTITY
        )
        self.assertEqual((totals["provisional"], totals["not_run"]), (2, 10))
        state, pointer = self.publication.build_publication(
            self.fixture.claimed,
            self.fixture.head,
            bundle,
            now="2026-01-01T00:10:00+00:00",
            experiment=EXPERIMENT,
            planning=compose_planning(EXPERIMENT),
            identity=IDENTITY,
        )
        self.assertEqual(state["batches"][-1]["result"], pointer)
        self.assertEqual(pointer["bundle_sha256"], digest(encode(bundle)))
        self.assertEqual(
            reviewed_journal().checks.result(bundle, self.fixture.batch, self.fixture.head), totals
        )


class TestValidateLiveBundle(unittest.TestCase):
    def setUp(self):
        self.fixture = ExecutionFixture()
        self.publication = compose_publication()

    def test_enforces_runner_and_observed_result_limits(self):
        from dataclasses import replace

        from features.auditor.execution.execution_publication_service import validate_runner_bundle
        from features.auditor.tests.fixtures import EXPERIMENT, IDENTITY

        runner = self.fixture.runner
        bundle = self.fixture.observed()

        def limited(size):
            return replace(
                EXPERIMENT,
                profile=replace(
                    EXPERIMENT.profile,
                    policy=replace(EXPERIMENT.profile.policy, max_result_bytes=size),
                ),
            )

        with self.assertRaisesRegex(ValidationError, "result_size"):
            validate_runner_bundle(
                runner,
                self.fixture.batch,
                self.fixture.head,
                experiment=limited(len(encode(runner)) - 1),
            )
        with self.assertRaisesRegex(ValidationError, "result_size"):
            self.publication.validate_live_bundle(
                bundle,
                self.fixture.batch,
                self.fixture.head,
                experiment=limited(len(encode(bundle)) - 1),
                identity=IDENTITY,
            )

    def test_rejects_untrusted_modes_and_spacing(self):
        for mode in ("rehearsal", "mock"):
            with self.assertRaises(ValidationError):
                self.fixture.observe_runner(dict(self.fixture.runner, mode=mode))
        altered = deepcopy(self.fixture.runner)
        altered["ledger"][1]["reserved_at"] = "2026-01-01T00:04:02+00:00"
        with self.assertRaisesRegex(ValidationError, "result_live_spacing"):
            self.fixture.observe_runner(altered)
        altered = deepcopy(self.fixture.runner)
        altered["records"][0]["decision"]["rationale"] = "OFFLINE FIXTURE ONLY"
        with self.assertRaisesRegex(ValidationError, "result_fixture_marker"):
            self.fixture.observe_runner(altered)

    def test_requires_completion_before_expiry(self):
        # The final attempted request may start within the window but finish
        # at or after its expiry. Neither case may be published as live.
        for finished_at in ("2026-01-01T01:00:00+00:00", "2026-01-01T01:00:00.000001+00:00"):
            with self.subTest(finished_at=finished_at):
                altered = deepcopy(self.fixture.runner)
                altered["ledger"][1]["finished_at"] = finished_at
                with self.assertRaisesRegex(ValidationError, "result_live_expiry"):
                    self.fixture.observe_runner(altered)
                # Unknown outcomes must not bypass the deadline either.
                altered["records"][1] = {
                    "identity": altered["records"][1]["identity"],
                    "status": "transport_unknown_outcome",
                }
                altered["ledger"][1].update(
                    status="unknown",
                    receipt={
                        "status": "transport_unknown_outcome",
                        "usage": None,
                        "response_sha256": None,
                        "reservation_exceeded": False,
                    },
                )
                with self.assertRaisesRegex(ValidationError, "result_live_expiry"):
                    self.fixture.observe_runner(altered)
        valid = deepcopy(self.fixture.runner)
        valid["ledger"][1]["finished_at"] = "2026-01-01T00:59:59.999999+00:00"
        self.assertEqual(
            self.publication.validate_live_bundle(
                self.fixture.observe_runner(valid),
                self.fixture.batch,
                self.fixture.head,
                experiment=EXPERIMENT,
                identity=IDENTITY,
            )["provisional"],
            2,
        )

    def test_rejects_untrusted_origin_fields(self):
        for key, value in (
            ("workflow", "other"),
            ("job", "verify"),
            ("run_attempt", 2),
            ("run_attempt", True),
            ("job_id", "0"),
            ("receipt_sha256", "f" * 64),
            ("execution_authorized", True),
        ):
            bundle = self.fixture.observed()
            bundle["origin"][key] = value
            with self.subTest(field=key, value=value), self.assertRaises(ValidationError):
                self.publication.validate_live_bundle(
                    bundle,
                    self.fixture.batch,
                    self.fixture.head,
                    experiment=EXPERIMENT,
                    identity=IDENTITY,
                )

    def test_rejects_unobserved_claim(self):
        state = deepcopy(self.fixture.claimed)
        batch = state["batches"][-1]
        del batch["claim"]["observation"]
        bundle = self.fixture.observed()
        for validate in (
            partial(
                self.publication.validate_live_bundle, experiment=EXPERIMENT, identity=IDENTITY
            ),
            reviewed_journal().checks.result,
        ):
            with self.assertRaisesRegex(ValidationError, "controller_observation"):
                validate(bundle, batch, self.fixture.head)
        with self.assertRaisesRegex(ValidationError, "controller_observation"):
            self.publication.build_publication(
                state,
                self.fixture.head,
                bundle,
                now="2026-01-01T00:10:00+00:00",
                experiment=EXPERIMENT,
                planning=compose_planning(EXPERIMENT),
                identity=IDENTITY,
            )
        with self.assertRaisesRegex(ValidationError, "controller_observation"):
            self.fixture.check_claim_readback(after=(self.fixture.head, state))

    def test_rejects_unsupported_receipt_format(self):
        original = self.fixture.observed()
        runner = {k: v for k, v in original.items() if k not in ("origin", "version")}
        runner["schema"] = "unsupported-execution-results"
        invalid = {
            **runner,
            "origin": dict(original["origin"], receipt_sha256=digest(encode(runner))),
        }
        with self.assertRaisesRegex(ValidationError, "result_schema"):
            reviewed_journal().checks.result(invalid, self.fixture.batch, self.fixture.head)
        with self.assertRaisesRegex(ValidationError, "result_schema"):
            self.publication.build_publication(
                self.fixture.claimed,
                self.fixture.head,
                invalid,
                now="2026-01-01T00:10:00+00:00",
                experiment=EXPERIMENT,
                planning=compose_planning(EXPERIMENT),
                identity=IDENTITY,
            )
        with self.assertRaisesRegex(ValidationError, "result_schema"):
            publication.encode_runner_receipt(
                runner, self.fixture.batch, self.fixture.head, experiment=EXPERIMENT
            )
        from features.auditor.execution.github_adapter import encode_receipt_lines

        with self.assertRaisesRegex(ValidationError, "result_schema"):
            self.publication.attach_observed_receipt(
                "\n".join(encode_receipt_lines(runner)),
                batch=self.fixture.batch,
                claim_commit=self.fixture.head,
                observation=self.fixture.final_observation,
                experiment=EXPERIMENT,
                identity=IDENTITY,
            )

    def test_rejects_changed_run_id(self):
        bundle = self.fixture.observed()
        bundle["origin"]["run_id"] = "124"
        with self.assertRaises(ValidationError):
            self.publication.validate_live_bundle(
                bundle,
                self.fixture.batch,
                self.fixture.head,
                experiment=EXPERIMENT,
                identity=IDENTITY,
            )


class TestAttachObservedReceipt(unittest.TestCase):
    def setUp(self):
        self.fixture = ExecutionFixture()
        self.publication = compose_publication()

    def test_rejects_changed_job(self):
        job = dict(
            self.fixture.final_job,
            id=457,
            url=self.fixture.final_job["url"].replace("/456", "/457"),
        )
        other = compose_github().observe_workflow(
            self.fixture.final_run,
            job,
            run_id=self.fixture.binding["run_id"],
            activation_sha=self.fixture.binding["activation_sha"],
            phase="finalize",
            identity=IDENTITY,
        )
        with self.assertRaisesRegex(ValidationError, "controller_observed_job_changed"):
            self.publication.attach_observed_receipt(
                "\n".join(
                    publication.encode_runner_receipt(
                        self.fixture.runner,
                        self.fixture.batch,
                        self.fixture.head,
                        experiment=EXPERIMENT,
                    )
                ),
                batch=self.fixture.batch,
                claim_commit=self.fixture.head,
                observation=other,
                experiment=EXPERIMENT,
                identity=IDENTITY,
            )


class TestReceiptLines(unittest.TestCase):
    def setUp(self):
        self.fixture = ExecutionFixture()
        self.publication = compose_publication()

    def test_requires_current_schema_and_modes(self):
        missing = dict(self.fixture.runner)
        del missing["version"]
        invalid = [
            missing,
            dict(self.fixture.runner, schema="unknown"),
            dict(self.fixture.runner, extra=True),
        ]
        invalid += [dict(self.fixture.runner, version=v) for v in (0, 1, 3, True, "2", None)]
        for runner in invalid:
            with (
                self.subTest(version=runner.get("version")),
                self.assertRaisesRegex(ValidationError, "result_schema"),
            ):
                publication.encode_runner_receipt(
                    runner, self.fixture.batch, self.fixture.head, experiment=EXPERIMENT
                )
        for mode in ("offline_mock", "academic_offline_rehearsal", "academic_live"):
            with (
                self.subTest(mode=mode),
                self.assertRaisesRegex(ValidationError, "result_mock_only"),
            ):
                publication.encode_runner_receipt(
                    dict(self.fixture.runner, mode=mode),
                    self.fixture.batch,
                    self.fixture.head,
                    experiment=EXPERIMENT,
                )
