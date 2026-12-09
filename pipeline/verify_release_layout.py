"""Verify the v0.1 operational boundary and archived workflow integrity."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
ACTIVE="knowledge-release-v01.yml"
ARCHIVE="pipeline/experiments/workflows"
LEGACY=(
    "knowledge-ai-auditor.yml","knowledge-attempt-journal.yml",
    "knowledge-audit.yml","knowledge-cloud-checkpoints.yml",
    "knowledge-code-diagnosis.yml","knowledge-compare.yml",
    "knowledge-frameworks.yml","knowledge-grade6.yml",
    "knowledge-groq-access.yml","knowledge-groq-smoke.yml",
    "knowledge-k12.yml","knowledge-learning-commons.yml",
    "knowledge-lexical.yml","knowledge-live-synthetic-queue.yml",
    "knowledge-queue-control.yml","knowledge-rebuild-wa-va.yml",
    "knowledge-reconcile.yml","knowledge-reference-audit.yml",
    "knowledge-release-freeze.yml","knowledge-release-manifest.yml",
    "knowledge-source-probe.yml","knowledge-synthetic-queue.yml",
    "knowledge-synthetic-worker.yml","knowledge-verified-evidence.yml",
    "knowledge-wa-va-groq-pilot.yml","knowledge-wa-va-groq-preflight.yml",
    "knowledge-wa-va-review.yml","knowledge-wa-va.yml",
    "knowledge-workbook-schema.yml",
)
MIGRATION="knowledge-consolidate-v01.yml"

def check(condition,message):
    if not condition:
        raise ValueError(message)

def verify(root=ROOT):
    workflow_dir=root/".github/workflows"
    active={p.name for p in workflow_dir.iterdir()
            if p.is_file() and p.name.startswith("knowledge-") and p.suffix in (".yml",".yaml")}
    check(active=={ACTIVE},"unexpected_active_knowledge_workflows")
    archive=root/ARCHIVE
    index=json.loads((archive/"index.json").read_bytes())
    check(index["schema"]=="knowledge-workflow-archive-v1","archive_schema")
    names=set(LEGACY)|{MIGRATION}
    rows=index["workflows"]
    check(len(rows)==len(names) and {r["name"] for r in rows}==names,"archive_index_names")
    check({p.name for p in archive.glob("*.yml")}==names,"archive_file_set")
    for r in rows:
        name=r["name"]
        check(r["original_path"]==".github/workflows/"+name and
              r["archived_path"]==ARCHIVE+"/"+name,"archive_path")
        raw=(archive/name).read_bytes()
        check(len(raw)==r["size_bytes"] and hashlib.sha256(("blob "+str(len(raw))+"\0").encode()+raw).hexdigest()==r["git_blob_sha256"],
              "archive_integrity:"+name)
    ci=(workflow_dir/ACTIVE).read_text(encoding="utf-8")
    for forbidden in ("secrets.", "contents: write", "pull_request_target", "git push",
                      "GROQ_API_KEY", "OPENAI_API_KEY", "download-artifact",
                      "schedule:", "wa_va_groq_pilot.py --", "workflow_run:"):
        check(forbidden not in ci,"unsafe_release_ci:"+forbidden)
    check("contents: read" in ci and "pull_request:" in ci and
          "python pipeline/verify_release_manifest.py" in ci and
          "python pipeline/test_scientific_review.py" in ci,"release_entrypoints")
    return {"active_knowledge_workflows":len(active),"archived_original_workflows":len(LEGACY),
            "archived_migration_workflows":1,"archive_files_verified":len(rows),
            "routine_inference_enabled":False,"routine_state_writes_enabled":False}

if __name__=="__main__":
    print(json.dumps(verify(),sort_keys=True))
