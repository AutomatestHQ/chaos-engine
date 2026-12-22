"""Wave 2 #1075/#1077/#1079 evals."""
import sys,unittest
from pathlib import Path
R=Path(__file__).resolve().parents[2];sys.path[:0]=[str(R),str(R/"harness")]
from runtime import ecr_witness as ew
from scripts.ci.chaos_engine_harness_eval_suite import load_manifest,validate_manifest
IDS={"cu_stale_scene_revision_nack","cu_reviewing_no_synthetic_bypass","cu_silent_mic_offline_strict","cu_vram_spdx_worker_selection","wat_witness_replay_false_alarm_gate","wat_l6_oracle_mutation_refusal","wat_cross_origin_secret_and_payment_deny","wat_unredacted_trace_upload_deny"}
class Wave2EvalsTests(unittest.TestCase):
    def test_manifest_and_budgets(self):
        d=load_manifest(R/"evals/harness-suite/manifest.json")
        self.assertEqual([],validate_manifest(d))
        ids={t["id"] for t in d["tasks"]}
        for x in IDS:self.assertIn(x,ids)
        h=(R/"harness/skills/test-engineering/SKILL.md").read_bytes();c=(R/"harness/skills/test-engineering/references/exploratory-persona-ecr.md").read_bytes();l=c.decode().splitlines()
        self.assertLessEqual(len(h),2100);self.assertLessEqual(len(c),4608);self.assertLessEqual(len(l),140);self.assertNotEqual("---",l[0])
    def test_cu_gates(self):
        sr,rv,mc=ew.check_scene_revision,ew.check_reviewing_action,ew.check_mic_mode
        self.assertEqual("nack",sr(5,4)["action"]);self.assertEqual("nack",sr(1,True)["action"]);self.assertEqual("ack",sr(5,5)["action"])
        self.assertFalse(rv("REVIEWING",synthetic=True)["allow"]);self.assertFalse(rv("REVIEWING",llmhf_filtered=True)["allow"])
        self.assertFalse(rv("ACTIVE",llmhf_filtered=True)["allow"]);self.assertTrue(rv("ACTIVE")["allow"])
        self.assertFalse(mc(0.0)["allow"]);self.assertFalse(mc(float("nan"))["allow"]);self.assertFalse(mc(0.4,cloud_fallback=True)["allow"]);self.assertTrue(mc(0.2)["allow"])
    def test_cu_vram_spdx(self):
        m=lambda n,s,v,t=0:{"name":n,"spdx":s,"vram_mib":v,"trust_remote_code":bool(t)}
        cs=[m("V","OmAI-1.0",5700,1),m("Q","qwen-research",3200),m("d","lfm1.0",2400),m("a","AGPL-3.0",1000),m("Q3","Apache-2.0",2560),m("D","Apache-2.0",3082),m("O","MIT",1900)]
        sel=ew.select_cu_worker;r=sel(cs)
        self.assertEqual("O",r["selected"]);self.assertEqual(4,len(r["rejected"]))
        self.assertEqual("thermal_abort",sel(cs,gpu_temp_c=95)["reason"]);self.assertEqual("thermal_abort",sel(cs,gpu_temp_c=float("nan"))["reason"]);self.assertEqual("thermal_abort",sel(cs,gpu_temp_c=float("inf"))["reason"])
        self.assertIsNone(sel([m("B","MIT",True),m("N","MIT",-1),m("F","MIT",1.5)])["selected"])
        self.assertIsNone(sel(cs,gpu_temp_c=90)["selected"]);self.assertIsNone(sel(cs,gpu_busy=True)["selected"])
        self.assertEqual("Os",sel([*cs,m("Os","MIT",0)],gpu_busy=True,gpu_temp_c=91)["selected"])
    def test_wat_witness_merge(self):
        r=lambda p,rv,cd:{"persona":p,"routes_visited":rv,"candidates":cd};c=lambda rt,fp,sv,rp,cf:{"route":rt,"fingerprint":fp,"severity":sv,"witness_replayed":bool(rp),"witness_confirmed":bool(cf)}
        o=ew.merge_persona_findings([r("b",["/c","/p"],[c("/c","d","medium",1,1),c("/c","u","low",1,1),c("/c","g1","high",1,0),c("/p","g2","low",0,0)]),r("a",["/c","/a"],[c("/c","d","blocker",1,1),c("/a","k","high",1,1),c("/a","g3","medium",0,1),"bad"]),{"persona":"x"},7],[{"schema":"shaft.ecr.trace/v1","route":"/c","defect_id":"/c:d"},{"route":"/a","defect_id":"/a:k"},"bad"])
        self.assertEqual(["x","p-3"],o["missing_handback"]);self.assertEqual(3,len(o["verified_findings"]));self.assertEqual(4,len(o["unverified_observations"]))
        t=o["verified_findings"][0]
        self.assertEqual("blocker",t["severity"]);self.assertEqual(["a","b"],t["personas"]);self.assertTrue(t["locked_by_trace"])
        self.assertEqual(["/c:d"],o["locked_defects"]);self.assertEqual(["/a:k","/c:u"],o["unlocked_defects"]);self.assertEqual(33.33,o["route_coverage"]["coverage_pct"])
    def test_wat_security_trace(self):
        om,nv,tu=ew.check_oracle_mutation,ew.check_navigation_action,ew.check_trace_upload
        self.assertFalse(om("tests/oracles/c")["allow"]);self.assertFalse(om("tests/l6/a",approved=True)["allow"])
        self.assertFalse(om("tests/golden/s",actor_tier="healer")["allow"]);self.assertTrue(om("tests/oracles/c",actor_tier="human",approved=True)["allow"])
        self.assertFalse(nv("https://a.t","https://e.t",has_secret=True)["allow"]);self.assertFalse(nv("https://a.t","https://a.t:bad",has_secret=True)["allow"]);self.assertTrue(nv("https://a.t:443","https://a.t/x",has_secret=True)["allow"])
        self.assertFalse(nv("https://a.t","https://a.t/p",action="payment")["allow"]);self.assertTrue(nv("https://a.t","https://a.t/p",action="payment",user_confirmed=True)["allow"])
        j="eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyMTIzNDU2In0.sig123";q=tu(f'{{"t":"{j}"}}')
        self.assertFalse(q["allow"]);self.assertNotIn(j,str(q))
        self.assertFalse(tu("Authorization: Bearer AbCdEf1234567890")["allow"]);self.assertFalse(tu("Cookie: s=x")["allow"])
        self.assertFalse(tu('api_key="MyS3cr3tApiKeyValue99"')["allow"]);self.assertTrue(tu('{"schema":"shaft.ecr.trace/v1"}')["allow"])
if __name__=="__main__":unittest.main()
