"""Check the exact public release and reviewed experiment candidate inventory."""
import json
import unittest
from validate_manifest import ROOT, MANIFEST
from auditor import compose_context, compose_experiment
from auditor.models.context import ExecutionTrust
from auditor.services.owner import compose_journal
from auditor.protocols import academic_alignment

EXPERIMENT_DIR = "data/reviews/wa-va-math-v2"
EXPERIMENT_FILES = {f"{EXPERIMENT_DIR}/{name}" for name in (
    "protocol.json", "tasks.json", "source-rights.json", "profile.json", "infrastructure.json")}
EXPERIMENT_PROFILE_BLOB = "2250ec71a5d125cc57a1cee53be9f1d23a191f4fcc23595bf58b53e30344246f"

INFRASTRUCTURE_SHA256 = "2a117a045dbd3dd941aa7f406406d4a542fd79bc37624c8750308e1acf7db7b1"

class DataInventoryTests(unittest.TestCase):
    def test_public_data_inventory(self):
        m=json.loads((ROOT/MANIFEST).read_bytes())
        expected={MANIFEST}|{r["path"] for r in m["generated"]+m["evidence_objects"]}|EXPERIMENT_FILES
        entries=list((ROOT/"data").rglob("*"))
        self.assertFalse(any(p.is_symlink() for p in entries))
        actual={p.relative_to(ROOT).as_posix() for p in entries if p.is_file()}
        self.assertEqual(actual,expected)
        self.assertTrue(all((ROOT/path).stat().st_size<=20*1024*1024 for path in actual))


    def test_alignment_candidate_metadata(self):
        experiment = compose_experiment(
            profile_path=f"{EXPERIMENT_DIR}/profile.json",
            expected_blob=EXPERIMENT_PROFILE_BLOB, repository_root=ROOT,
            method=academic_alignment)
        self.assertEqual(experiment.profile.protocol_bytes, (
            ROOT/"pipeline/src/auditor/protocols/academic_alignment.json").read_bytes())
        self.assertEqual(len(experiment.tasks()), 4)
        report = experiment.validate_plan()
        self.assertEqual(report["descriptor_count"], 35)
        self.assertEqual(len(report["requests"]), 12)
        self.assertEqual(experiment.profile.policy.reserved_tokens, 65915)
        self.assertEqual(experiment.profile.policy.paid_budget, 0)
        self.assertEqual(report["provider_calls"], 0)
        self.assertIs(report["execution_authorized"], False)
        self.assertIs(json.loads(experiment.profile.source_rights_bytes)["execution_authorized"], False)


    def test_alignment_candidate_infrastructure(self):
        trust = ExecutionTrust(
            ROOT / EXPERIMENT_DIR / "infrastructure.json",
            INFRASTRUCTURE_SHA256, EXPERIMENT_PROFILE_BLOB, "GROQ_API_KEY")
        context = compose_context(deployment=trust, reviewed_revision="a"*64)
        experiment = compose_experiment(
            profile_path=f"{EXPERIMENT_DIR}/profile.json",
            expected_blob=trust.profile_blob, repository_root=ROOT,
            method=academic_alignment)
        store = compose_journal(configuration=context.journal,
            experiment=experiment, context=context)
        self.assertEqual(store.genesis, "3c28c3c1ce98e86f0a4afc1abd0308c37a951cd297acf316bfb86f99c3d66cde")
        self.assertEqual(store.ref, "refs/heads/feature/ai-auditor/reservation-journal-v2")
        self.assertEqual(context.identity.workflow_id, 450414973)
        self.assertEqual(context.identity.workflow_path, ".github/workflows/ygg046-alignment-v2.yml")
        self.assertFalse((ROOT/context.identity.activation_path).exists())


    def test_alignment_workflow_uses_reviewed_pins_without_repository_variables(self):
        workflow = (ROOT / ".github/workflows/ygg046-alignment-v2.yml").read_text()
        self.assertIn(f"AUDITOR_PROFILE_BLOB: '{EXPERIMENT_PROFILE_BLOB}'", workflow)
        self.assertIn(f"AUDITOR_INFRASTRUCTURE_SHA256: '{INFRASTRUCTURE_SHA256}'", workflow)
        self.assertNotIn("vars.", workflow)
        self.assertIn("environment: ai-auditor", workflow)
        self.assertIn("contents: read", workflow)
        reservation_check = workflow.index("validate_reservation_binding(plan, store.read()")
        secret = workflow.index("secrets.GROQ_API_KEY")
        self.assertLess(reservation_check, secret)
        self.assertIn("env -u GROQ_API_KEY python", workflow)


if __name__=="__main__":
    unittest.main()
