"""Check R04 report against frozen data and the two original AI records."""
import copy
import json
import unittest
from pathlib import Path
from validate_manifest import ROOT, MANIFEST, blob_sha, sha, require, resolve_path

def verify_report(root=ROOT):
    m=json.loads((root/MANIFEST).read_bytes())
    r=m["scientific_review"]
    path=root/r["path"]
    raw=path.read_bytes()
    require(blob_sha(raw)==r["git_blob_sha256"],"review_report_blob")
    report=json.loads(raw)
    require(report["schema"]=="yggdrasil-scientific-review-v1" and
            report["release"]==m["release"] and not r["independent_adjudication"],
            "review_report_version")
    link=report["lineage"]
    snap_path=root/resolve_path(m,link["snapshot_path"])
    prior_path=root/resolve_path(m,link["prior_path"])
    task_path=root/resolve_path(m,link["task_path"])
    require(resolve_path(m,link["snapshot_path"])==m["inference"]["snapshot"] and
            resolve_path(m,link["prior_path"])==m["inference"]["prior"] and
            resolve_path(m,link["task_path"])==next(x["path"] for x in m["generated"] if x["id"]=="primary_tasks.json"),
            "review_report_paths")
    require(blob_sha(snap_path.read_bytes())==link["snapshot_git_blob"] and
            blob_sha(prior_path.read_bytes())==link["prior_git_blob"] and
            blob_sha(task_path.read_bytes())==link["task_git_blob"] and
            sha(task_path.read_bytes())==link["primary_tasks_sha256"],
            "review_report_input_hashes")
    snap=json.loads(snap_path.read_bytes())
    prior=json.loads(prior_path.read_bytes())
    tasks=json.loads(task_path.read_bytes())
    require(link["source_sha256"]==snap["source"]["nodes_sha256"]==prior["source_sha256"]
            and link["primary_tasks_sha256"]==snap["source"]["primary_tasks_sha256"]==prior["primary_tasks_sha256"]
            and link["pilot_run"]==snap["lineage"]["workflow_run"],"review_report_source")
    cases=report["cases"]
    attempts={a["task_id"]:a for a in snap["attempts"]}
    old={a["task_id"]:a for a in prior["decisions"]}
    require(len(cases)==4 and {c["task_id"] for c in cases}==set(attempts)=={t["task_id"] for t in tasks[:4]},
            "review_report_cases")
    task_map={t["task_id"]:t for t in tasks}
    relation_agreements=grade_agreements=contradictions=0
    for c in cases:
        tid=c["task_id"]
        a=attempts[tid]
        b=old[tid]
        task=task_map[tid]
        require(c["attempt_id"]==a["attempt_id"] and c["accepted_relation"] is None
                and c["status"]=="unresolved_pending_independent_source_review","review_report_status")
        require(c["prior"]=={"relation":b["proposed_relation"],"grade":b["grade_comparison"],"rationale":b["rationale"]},
                "review_report_prior")
        d=a["result"]["decision"]
        require(c["groq"]=={"relation":d["relation"],"grade":d["grade_comparison"],"rationale":d["rationale"],"evidence_ids":d["evidence_ids"]},
                "review_report_groq")
        for side in ("washington","virginia"):
            e=c["source_evidence"][side]
            require(e["primary"]==task[side]["node"] and
                    e["ancestor_ids"]==[[n["id"] for n in level] for level in task[side]["ancestors_by_distance"]],
                    "review_report_evidence")
            require(e["primary"]["id"] in d["evidence_ids"],"review_report_primary_citation")
        agree=b["proposed_relation"]==d["relation"]
        grade=b["grade_comparison"]==d["grade_comparison"]
        require(c["relation_agreement"] is agree and c["grade_agreement"] is grade,
                "review_report_agreement")
        relation_agreements+=agree
        grade_agreements+=grade
        if "label_rationale_direction_contradiction" in c["issues"]:
            require(d["relation"]=="wa_broader" and "Washington is a narrower version of Virginia" in d["rationale"],
                    "review_report_direction_evidence")
            contradictions+=1
    expected={"pairs":4,"relation_agreements":relation_agreements,"grade_agreements":grade_agreements,
              "relation_disagreements":4-relation_agreements,"label_rationale_contradictions":contradictions,
              "accepted_labels":0,"unresolved_pairs":4,"canonical_changes":0,"additional_provider_calls":0}
    require(report["summary"]==expected and contradictions==1 and
            r["accepted_labels"]==0 and r["unresolved_pairs"]==4,"review_report_summary")
    require(report["source_access"]["direct_text_access"]=="unavailable_in_review_session"
            and report["source_access"]["raw_text_exported"] is False,"review_report_limitation")
    return expected

class ScientificReviewTests(unittest.TestCase):
    def test_release_review(self):
        self.assertEqual(verify_report()["unresolved_pairs"],4)

if __name__=="__main__":
    print(json.dumps(verify_report(),sort_keys=True))
