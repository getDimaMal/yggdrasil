import json
import unittest

from wa_va_review_packet import prepare, task_id
from wa_va_matching import WA, VA


def node(ident, root, code, kind="Standard"):
    return {"id":ident,"framework_id":root,"statement_code":code,
            "normalized_type":kind,"grades":"6","case_uri":"https://example.org/"+ident}


def candidate(target, score=.5):
    return {"target_id":target,"rank":1,"score":score}


class PacketTests(unittest.TestCase):
    def fixture(self):
        w,v=node("w",WA,"W"),node("v",VA,"V")
        case=[w,v,node("wr",WA,"","Framework"),node("vr",VA,"","Framework")]
        edges=[{"source_id":"wr","target_id":"w"},{"source_id":"vr","target_id":"v"}]
        data={}
        for direction,source,target in (("wa_to_va","w","v"),("va_to_wa","v","w")):
            c=candidate(target)
            data[direction+"_audit_sample.json"]=[{"source_id":source,"stratum":"reciprocal_top1","top_candidate":c}]
            data[direction+"_candidates.json"]=[{"source_id":source,"candidates":[c]}]
        return case,edges,data

    def test_pair_dedup_and_blinding(self):
        case,edges,data=self.fixture()
        files=prepare(case,edges,data)
        summary=json.loads(files["summary.json"])
        tasks=json.loads(files["primary_tasks.json"])
        manifest=json.loads(files["sampling_manifest.json"])
        self.assertEqual(summary["sampled_queries"],2)
        self.assertEqual(summary["primary_unique_pairs"],1)
        self.assertEqual(tasks[0]["task_id"],task_id("w","v"))
        self.assertNotIn("score",files["primary_tasks.json"])
        self.assertNotIn("stratum",files["primary_tasks.json"])
        self.assertEqual(len(manifest["task_evidence"][tasks[0]["task_id"]]),2)
        self.assertEqual(tasks[0]["washington"]["ancestors_by_distance"][0][0]["id"],"wr")
        self.assertEqual(files,prepare(case,edges,data))

    def test_source_mismatch_rejected(self):
        case,edges,data=self.fixture()
        data["wa_to_va_audit_sample.json"][0]["top_candidate"]=candidate("v",.9)
        with self.assertRaisesRegex(ValueError,"Frozen top candidate mismatch"):
            prepare(case,edges,data)

    def test_cross_framework_edge_rejected(self):
        case,edges,data=self.fixture()
        edges.append({"source_id":"w","target_id":"v"})
        with self.assertRaisesRegex(ValueError,"Cross-framework"):
            prepare(case,edges,data)


if __name__=="__main__":
    unittest.main()
