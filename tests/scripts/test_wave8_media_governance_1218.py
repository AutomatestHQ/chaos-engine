"""Wave-8 media & governance tests (#1218)."""
import importlib.util as iu,unittest
from pathlib import Path
_S=iu.spec_from_file_location("v1218",Path(__file__).resolve().parents[2]/"harness/skills/security-audit/verify.py")
assert _S and _S.loader
V=iu.module_from_spec(_S);_S.loader.exec_module(V)
class T(unittest.TestCase):
 def test_sc(self):
  b=V.scan_media_supply_chain({"LICENSE":"MIT\nNOASSERTION","a":"yt-dlp -U --cookies-from-browser chrome","b":"x.shadowRoot.q().click()","c":"npx hyperframes events","d":"mod-script-pipe","f.ttf":"","v.mp3":"elevenlabs"})
  for k in("SELF-MUTATE","COOKIE-DB","CONSENT-CLICK","TELEMETRY","NAMED-PIPE","LICENSE-NOASSERTION","UNATTRIBUTED-FONT","BUNDLED-MP3"):self.assertTrue(any(f"CE-SC13-{k}" in h for h in b),k)
  self.assertIn("CE-SC13-LICENSE-NOASSERTION:<root>",V.scan_media_supply_chain({"x":"ok"}))
  self.assertIn("CE-SC13-SELF-MUTATE:u",V.scan_media_supply_chain({"LICENSE":"MIT","u":"yt-dlp --update"}))
  c=V.scan_media_supply_chain({"LICENSE":"MIT","PROVENANCE.md":"f.ttf OFL\nv.mp3 CC0\no.mp3 ElevenLabs","d/f.ttf":"","d/v.mp3":"","d/o.mp3":""})
  self.assertEqual(c,["CE-SC13-BUNDLED-MP3:d/o.mp3"])
  self.assertEqual(V.scan_media_supply_chain({"LICENSE":"MIT","PROVENANCE.md":"ex.ttf OFL","a.ttf":""}),["CE-SC13-UNATTRIBUTED-FONT:a.ttf"])
  self.assertIn("CE-SC13-LICENSE-NOASSERTION:<root>",V.scan_media_supply_chain({"sub\\LICENSE":"MIT","sub\\f.ttf":""}))
  self.assertEqual(V.scan_media_supply_chain({"LICENSE":"MIT","PROVENANCE.md":"f.ttf OFL","sub\\f.ttf":""}),[])
  self.assertTrue(any("ML-TORCH-LOAD-UNSAFE" in x for x in V.lint_ml_source("import torch\ntorch.load('x')\n")))
  self.assertEqual(V.check_intel_url("http://127.0.0.1/x")[0],False)
 def test_gov(self):
  self.assertEqual(V.check_eval_split({"A"},{"B"},{"C"}),[])
  self.assertEqual(V.check_eval_split({"A","d"},{"a"},{"D"}),["eval-split-leak:a","eval-split-denied:d"])
  self.assertTrue(V.can_promote_rule("x\nConfirmed-by: Owner (2026-12-23)\n"))
  for n in("x","Confirmed-by: ","Confirmed-by: X (2026-99-99)","Confirmed-by: X (2026-12-3)"):self.assertFalse(V.can_promote_rule(n),n)
 def test_i18n(self):
  self.assertEqual(V.tokenize_multilingual("مُقَدِّمَة Python 01_intro.mp4"),["مقدمة","python","01","intro","mp4"])
  self.assertEqual(V.lint_chapters([(0,"مقدمة"),(10,"مُقَدِّمَة"),(5,"Py")]),["chapter-dup:مُقَدِّمَة","chapter-order:5<10"])
  self.assertEqual(V.lint_chapters([(0,"مقدمة 01"),(20,"اختبار API")]),[])
  r=V.rank_outliers_by_format([{"format":"s","id":i,"views":v} for i,v in enumerate((10,10,10,30))]+[{"format":"l","id":i,"views":v} for i,v in enumerate((1,2,3))])
  self.assertEqual(r["l"],[])
  self.assertEqual((r["s"][0]["id"],r["s"][0]["ratio"]),(3,3.0))
  self.assertEqual(V.rank_outliers_by_format([{"format":"s","views":0}]*4)["s"][0]["ratio"],0.0)
 def test_base(self):
  self.assertEqual(V.classify(True,False,True),"confirmed")
  self.assertEqual(V.classify(True,True,True),"unconfirmed")
  self.assertEqual(V.scan_posture(False,True,False),"stop")
if __name__=="__main__":unittest.main()
