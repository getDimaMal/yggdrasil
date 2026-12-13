"""Read-only integration checks for retained execution evidence.

Check shared evidence relationships independently of the obsolete execution
implementations. The supported current contract is also checked with its
existing validators. Neither check can authorize execution.
"""
import json
import unittest

from data_paths import load_inventory
from validate_manifest import ROOT, sha
from auditor.models.integrity import encode, digest
from auditor.models.context import ExecutionTrust
from auditor.controllers.composition import compose_experiment, verify_finalized_experiment
from auditor.manifests import load_infrastructure
from auditor.models.approval import validate_owner_approval_schema
from auditor.models import journal
from auditor.protocols import academic_alignment
from auditor.services.publication import validate_live_bundle


class TestExperimentEvidence(unittest.TestCase):
    def test_retained_execution_evidence(self):
        _, local = load_inventory(ROOT)
        checked = 0
        for manifest_path, doc in local.items():
            with self.subTest(manifest=manifest_path):
                rows = doc["artifacts"]
                def records(*roles):
                    return [row for row in rows if row["role"] in roles]
                def read(row):
                    return json.loads((ROOT / row["path"]).read_bytes())
                states = records("journal-state", "legacy-journal-state")
                if (records("authorization")
                        or "terminal_commit" in doc.get("provenance", {})
                        or any(read(row).get("version") == 3 for row in records("infrastructure"))):
                    verify_finalized_experiment(ROOT, manifest_path, method=academic_alignment)
                    checked += 1
                    continue
                approvals = records("historical-authorization")
                results = records("result", "legacy-result")
                if not approvals:
                    continue
                self.assertTrue(states, "Archived approvals require terminal evidence")
                authorizations = {read(row)["plan"]["activation_id"]: read(row) for row in approvals}
                self.assertEqual(len(authorizations), len(approvals))
                bundles = {read(row)["binding"]["claim_commit"]: read(row) for row in results}
                self.assertEqual(len(bundles), len(results))
                consumed = set()
                for state_row in states:
                    state = read(state_row)
                    for batch in state["batches"]:
                        checked += 1
                        auth = authorizations.pop(batch["activation_id"])
                        approval, plan = auth["approval"], auth["plan"]
                        self.assertEqual(plan["approval_ref"], "owner-approval-" + digest(encode(approval)))
                        self.assertEqual(digest(encode(plan)), batch.get("plan_sha256", batch.get("plan_hash")))
                        for key in ("activation_id", "revision", "expires_at"):
                            self.assertEqual(approval[key], plan[key])
                            self.assertEqual(plan[key], batch[key])
                        self.assertEqual(approval["paid_budget"], plan["paid_budget"])
                        self.assertEqual(plan["paid_budget"], 0)
                        self.assertEqual(approval["rights_ref"], plan["rights_ref"])
                        self.assertEqual(plan["attempts"], batch["attempts"])
                        self.assertEqual(approval["requests"], len(batch["attempts"]))
                        self.assertEqual(approval["reserved_tokens"],
                                         sum(a["reserved_tokens"] for a in batch["attempts"]))
                        attempts = {a["identity"]["request_sha256"]: a for a in batch["attempts"]}
                        self.assertEqual(len(attempts), len(batch["attempts"]))
                        self.assertTrue(consumed.isdisjoint(attempts))
                        consumed.update(attempts)
                        claim = batch["claim"]
                        self.assertEqual(auth["reservation_commit"], claim["reservation_commit"])
                        self.assertNotEqual("closure" in batch, "result" in batch)
                        if "closure" in batch:
                            self.assertEqual(batch["closure"]["reason"], "unknown_outcome")
                            journal.validate_closure_observation(claim, batch["closure"]["observation"])
                        else:
                            pointer = batch["result"]
                            result = bundles.pop(pointer["claim_commit"])
                            self.assertEqual(digest(encode(result)), pointer["bundle_sha256"])
                            self.assertEqual(digest(encode({k: v for k, v in result.items() if k != "origin"})),
                                             result["origin"]["receipt_sha256"])
                            self.assertEqual(result["binding"], {
                                "activation_sha": claim["activation_sha"],
                                "claim_commit": pointer["claim_commit"],
                                "plan_sha256": digest(encode(plan)),
                                "reservation_commit": claim["reservation_commit"],
                                "run_id": claim["run_id"]})
                            self.assertEqual(result["canonical_changes"], 0)
                            self.assertEqual(len(result["records"]), len(attempts))
                            self.assertEqual(len(result["ledger"]), len(attempts))
                            ledger = {r["request_sha256"]: r for r in result["ledger"]}
                            self.assertEqual(set(ledger), set(attempts))
                            self.assertEqual({r["identity"]["request_sha256"] for r in result["records"]},
                                             set(attempts))
                            for record in result["records"]:
                                key = record["identity"]["request_sha256"]
                                self.assertEqual(record["identity"], attempts[key]["identity"])
                                self.assertEqual(ledger[key]["reserved_tokens"], attempts[key]["reserved_tokens"])
                                if record["status"] == "provisional":
                                    self.assertEqual(record["usage"], ledger[key]["receipt"]["usage"])
                                    self.assertEqual(record["response_sha256"], ledger[key]["receipt"]["response_sha256"])
                            provisional = [r for r in result["records"] if r["status"] == "provisional"]
                            not_run = sum(r["status"] == "not_run" for r in result["records"])
                            self.assertEqual(pointer["totals"], {
                                "attempts": len(attempts), "attempted": len(attempts) - not_run,
                                "provisional": len(provisional), "not_run": not_run,
                                "usage_unknown": len(attempts) - not_run - len(provisional),
                                "reported_tokens": sum(r["usage"]["total_tokens"] for r in provisional),
                                "reserved_tokens": sum(a["reserved_tokens"] for a in attempts.values()),
                                "overruns": sum(bool(r["receipt"] and r["receipt"]["reservation_exceeded"])
                                                for r in ledger.values())})
                        # Use the current contract only for compatible frozen profiles.
                        profiles = records("profile")
                        if profiles:
                            self.assertEqual(len(profiles), 1)
                            p = profiles[0]
                            experiment = compose_experiment(profile_path=p["path"],
                                expected_blob=p["git_blob_sha256"], repository_root=ROOT,
                                method=academic_alignment)
                            validate_owner_approval_schema(approval, expected_profile_blob=p["git_blob_sha256"])
                            self.assertEqual(experiment.receipt_contexts()[1], batch["attempts"])
                            journal.index_state(state, identity_check=experiment.validate_identity)
                            infra, = records("infrastructure")
                            trust = ExecutionTrust(ROOT / infra["path"], sha((ROOT / infra["path"]).read_bytes()),
                                                   p["git_blob_sha256"],
                                                   experiment.profile.validators[0].provider.credential_ref)
                            identity, _, _ = load_infrastructure(trust)
                            if "result" in batch:
                                self.assertEqual(validate_live_bundle(result, batch, pointer["claim_commit"],
                                    experiment=experiment, identity=identity), pointer["totals"])
                self.assertFalse(authorizations)
                self.assertFalse(bundles)
        self.assertGreater(checked, 0)
