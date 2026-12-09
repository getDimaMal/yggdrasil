"""Check R04 report against frozen data and the two original AI records."""
from collections import Counter
import json
import unittest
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


    def test_prior_review_provenance_and_quarantine(self):
        from review import LABELS, GRADE_LABELS
        m=json.loads((ROOT/MANIFEST).read_bytes())
        record=next(r for r in m["generated"] if r["id"]=="primary_tasks.json")
        tasks=json.loads((ROOT/record["path"]).read_bytes())
        nodes_record=next(r for r in m["generated"] if r["id"]=="framework_nodes.json")
        nodes={n["id"]:n for n in json.loads((ROOT/nodes_record["path"]).read_bytes())}
        task_ids=[t["task_id"] for t in tasks]
        self.assertEqual(task_ids,sorted(task_ids))
        by_task={t["task_id"]:t for t in tasks}
        source=next(s for s in m["sources"] if s["id"]=="lc-nodes")
        paths=sorted(o["path"] for o in m["evidence_objects"]
                     if o["role"]=="historical_ai_review" and "review_batch_" in o["path"])
        self.assertEqual(len(paths),2)
        seen=[]
        findings=[]
        for path in paths:
            batch=json.loads((ROOT/path).read_bytes())
            self.assertEqual(batch["source_sha256"],source["sha256"])
            self.assertEqual(batch["source_url"],source["url"])
            self.assertEqual(batch["primary_tasks_sha256"],record["sha256"])
            self.assertEqual(batch["accepted_labels"],0)
            self.assertIs(batch["main_graph_modified"],False)
            self.assertEqual(len(batch["decisions"]),16)
            self.assertEqual(Counter(d["proposed_relation"] for d in batch["decisions"]),batch["counts"])
            for d in batch["decisions"]:
                tid=d["task_id"]
                seen.append(tid)
                task=by_task.get(tid)
                issues=[]
                if task is None:
                    issues.append("task_id_not_in_frozen_sample")
                else:
                    for side,short in (("washington","wa"),("virginia","va")):
                        n=task[side]["node"]
                        if d[short+"_code"]!=n["statement_code"]:
                            issues.append(short+"_code_mismatch")
                        if short+"_node_id" in d and d[short+"_node_id"]!=n["id"]:
                            issues.append(short+"_node_id_mismatch")
                        if nodes[n["id"]]["attribution"]!=n["attribution"] or n["license"]!=m["rights"]["license"] or not n["attribution"].strip():
                            issues.append(short+"_attribution_mismatch")
                if d["review_status"]!="ai_provisional_verified_source" or d["proposed_relation"] not in LABELS or d["grade_comparison"] not in GRADE_LABELS or not d["rationale"].strip():
                    issues.append("invalid_provisional_record")
                if issues:
                    findings.append({"task_id":tid,"batch":path,"issues":issues})
        diagnostic={"total_records":len(seen),"unique_ids":len(set(seen)),
                    "matching_record_count":len(seen)-len(findings),
                    "expected_first_32_order":seen==task_ids[:32],"findings":findings}
        audit=m["prior_review_audit"]
        self.assertEqual(diagnostic,audit["diagnostic"])
        self.assertEqual(audit["status"],"one_record_quarantined_all_provisional")
        quarantined=audit["dispositions"]
        self.assertEqual({r["task_id"] for r in quarantined},{r["task_id"] for r in findings})
        self.assertEqual(len(quarantined),len(findings))
        for r in quarantined:
            self.assertEqual(r["status"],"quarantined_unresolved_task_identity")
            self.assertIs(r["eligible_for_analysis"],False)
            self.assertIs(r["eligible_for_benchmark"],False)
            self.assertIs(r["eligible_for_canonical_integration"],False)
            self.assertEqual(r["batch"],next(f["batch"] for f in findings if f["task_id"]==r["task_id"]))
            batch=json.loads((ROOT/r["batch"]).read_bytes())
            original=next(d for d in batch["decisions"] if d["task_id"]==r["task_id"])
            self.assertEqual((r["wa_code"],r["va_code"]),(original["wa_code"],original["va_code"]))
        snap=json.loads((ROOT/m["inference"]["snapshot"]).read_bytes())
        self.assertTrue({r["task_id"] for r in quarantined}.isdisjoint(a["task_id"] for a in snap["attempts"]))
        print("PRIOR_REVIEW_PROVENANCE "+json.dumps(diagnostic,sort_keys=True))

    def test_public_data_inventory(self):
        m=json.loads((ROOT/MANIFEST).read_bytes())
        expected={MANIFEST}|{r["path"] for r in m["generated"]+m["evidence_objects"]}
        entries=list((ROOT/"data").rglob("*"))
        self.assertFalse(any(p.is_symlink() for p in entries))
        actual={p.relative_to(ROOT).as_posix() for p in entries if p.is_file()}
        self.assertEqual(actual,expected)
        self.assertTrue(all((ROOT/path).stat().st_size<=20*1024*1024 for path in actual))

if __name__=="__main__":
    print(json.dumps(verify_report(),sort_keys=True))
