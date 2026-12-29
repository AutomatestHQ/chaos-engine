# SPDX-License-Identifier: MIT
"""Tests for Caliber v2.1 motion governor and future-app scaffolder."""
import json, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"))
import caliber_v2_motion_and_component_governor as g
import caliber_future_app_scaffolder as sc

class TestCaliberV21(unittest.TestCase):
 def test_scaffolder_and_fs_safety(self) -> None:
  for t in sc.TARGETS:
   b = sc.build_scaffold(t, "Ｃｈａｏｓ  ＶＲ" if t == "android" else "Caliber App")
   self.assertEqual(g.audit_caliber_v21_bundle(b["spec"], b["theme_css"]), [])
   self.assertEqual(g.audit_responsive_and_launch_contracts(b["theme_css"], 1), [])
   self.assertEqual(g.audit_design_md_taste(b["design_md"], is_chaos=(t == "android")), [])
   self.assertNotIn("\u2014", b["theme_css"])
   self.assertEqual(len(b["spec"]["components"]), 12)
   self.assertEqual(len(b["spec"]["motion_skills"]), 10)
  self.assertIn("emblem", sc.build_scaffold("android", "Ｃｈａｏｓ  ＶＲ")["tokens"])
  with tempfile.TemporaryDirectory() as td:
   out = Path(td) / "kit"
   self.assertEqual(sorted(sc.write_scaffold(out, "web", "Chaos Hub")), ["DESIGN.md", "caliber-spec.json", "theme.css", "tokens.json"])
   sym = Path(td) / "sym"
   sym.symlink_to(out)
   for bad_out in (sym, sym / "escaped", out / ".." / "x", out / "DESIGN.md"):
    with self.assertRaises(ValueError):
     sc.write_scaffold(bad_out, "web")
   (out / "theme.css").unlink()
   (out / "theme.css").symlink_to(out / "DESIGN.md")
   with self.assertRaises(ValueError):
    sc.write_scaffold(out, "web")
   (out / "tokens.json").unlink()
   import os
   os.mkfifo(out / "tokens.json")
   with self.assertRaises(ValueError):
    sc.write_scaffold(out, "web")
  for bad_b in ("", " " * 100 + "A", "Bad \u2014 Name", "Foo\n## Hack", "x\x00y", "ｄｉａｌｋｉｔ", "Chaos VR #005596", "App #F2F7FC", "A" * 81):
   with self.assertRaises(ValueError):
    sc.build_scaffold("web", bad_b)
  with self.assertRaises(ValueError):
   sc.build_scaffold("watchos")

 def test_math_helpers(self) -> None:
  self.assertEqual(g.rubber_band_offset(0, 100), 0.0)
  self.assertEqual(g.rubber_band_offset(-5, 100), 0.0)
  self.assertAlmostEqual(g.rubber_band_offset(100, 100), 5500.0 / 155.0)
  self.assertAlmostEqual(g.rubber_band_offset(1e200, 1e200), (0.55 / 1.55) * 1e200)
  self.assertTrue(g.rubber_band_offset(1e308, 1e308, 2.0) > 0)
  self.assertEqual(g.concentric_outer_radius(12, 8), 20.0)
  for fn, args in ((g.rubber_band_offset, (float("nan"), 10)), (g.rubber_band_offset, (True, 10)), (g.rubber_band_offset, ("1", 10)), (g.rubber_band_offset, (10**400, 10)), (g.rubber_band_offset, (10, 10, -0.1)), (g.concentric_outer_radius, (-1, 4)), (g.concentric_outer_radius, (True, 4)), (g.concentric_outer_radius, (1e308, 1e308)), (g.concentric_outer_radius, (10**400, 4))):
   with self.assertRaises(ValueError):
    fn(*args)

 def test_bundle_r1_adversarial_bypasses(self) -> None:
  b = sc.build_scaffold("web", "Chaos VR")
  good = b["theme_css"]
  self.assertEqual(g.audit_caliber_v21_bundle(b["spec"], good + "\n.a{transition:border-color 180ms ease;}\n.b{outline:none;}.b:focus-visible{outline:2px solid rgb(255,0,0);}\n.c{outline:none;}.c:focus-visible{outline-style:solid;outline-width:2px;outline-color:#64748B;}\n.d{outline:none;}.d:focus-visible{outline:2px solid #64748B;}.d:focus-visible{color:red;}\n.e{outline:none;}.e:focus-visible{box-shadow:0 0 0 2px #64748B, 0 0 0 0 rgba(0,0,0,0);}"), [])
  self.assertEqual(g.audit_responsive_and_launch_contracts(".bar{position:fixed;bottom:0;padding-bottom:env(safe-area-inset-bottom);height:56px;}.bar2{position:fixed;inset-inline:0;padding-block-end:env(safe-area-inset-bottom);bottom:0;}.bar3{position:fixed;bottom:0;padding:12px 16px calc(12px + env(safe-area-inset-bottom)) 16px;}.bar4{position:fixed;bottom:0;bottom:20px;}", 1), [])
  for bad_num_css in (".x{color:rgb(1e309,0,0);}", ".x{color:rgb(1e308%,0,0);}", ".x{color:hsl(1.2.3,50%,50%);}"):
   self.assertEqual(g.audit_caliber_v21_bundle(b["spec"], good + bad_num_css), [], bad_num_css)
  self.assertIn("NO_LEGACY_HEX:#FFB547", g.audit_caliber_v21_bundle(b["spec"], good + "\n.x{color:hsl(3.6e1,1e2%,6.4e1%);}"))
  self.assertIn("REDUCED_MOTION", g.audit_caliber_v21_bundle(b["spec"], ".a{color:red;}@media(prefers-reduced-motion:reduce){.a{transition-duration:;}}"))
  for rcss in (".bar{position:fixed;bottom:0;padding:0 0 calc(0*env(safe-area-inset-bottom));}", ".bar{position:fixed;bottom:0;padding-block:0 calc(0*env(safe-area-inset-bottom));}"):
   self.assertIn("MISSING_SAFE_AREA_INSET_BOTTOM", g.audit_responsive_and_launch_contracts(rcss, 1), rcss)
  self.assertEqual(sc.build_scaffold("web", "rgb(1e309,0,0)")["brand"], "rgb(1e309,0,0)")
  self.assertEqual(g.audit_caliber_v21_bundle(b["spec"], good + "\n.a{transition:transform 180ms cubic-bezier(0.22, 1, 0.36, 1);}\n.m{transform:matrix(0,1,-1,0,0,0);}\n.c:hover{@media(hover:hover){color:red;}}\n.nb{outline:none;&:focus-visible{outline:2px solid #64748B;}}\n.u{background:url(data:image/svg+xml;utf8,<svg/>);}"), [])
  self.assertEqual(g.audit_responsive_and_launch_contracts(".bar{position:fixed;bottom:;inset-block-end:;}", 1), [])
  for css_bad in (".a{transform:scale(0);", '.a{content:"\n.b{scale:0;}'):
   self.assertIn("NO_SCALE_ZERO", g.audit_caliber_v21_bundle(b["spec"], good + "\n" + css_bad), css_bad)
  for css_bad in (".a{transition:ease 200ms;}", ".a{transition:padding-block-end 100ms;}", "@-webkit-keyframes k{from{width:0;}to{width:9px;}}"):
   self.assertIn("NO_LAYOUT_ANIM", g.audit_caliber_v21_bundle(b["spec"], good + "\n" + css_bad), css_bad)
  for css_bad in (".a{color:red;}@media(prefers-reduced-motion:reduce){.a{transition:transform 400ms ease;}}", ".a{color:red;}@media print and (prefers-reduced-motion:reduce){.a{transition-duration:0ms;}}", ".a{color:red;}@mediaa(prefers-reduced-motion:reduce){.a{transition-duration:0ms;}}"):
   self.assertIn("REDUCED_MOTION", g.audit_caliber_v21_bundle(b["spec"], css_bad), css_bad)
  self.assertIn("HOVER_GUARD", g.audit_caliber_v21_bundle(b["spec"], good + "\n@media print and (hover:hover){.c:hover{opacity:.5;}}"))
  for css_bad in (".btn{outline:none;}.btn:focus-visible{box-shadow:0 0 0 0 rgb(1,0,0);}", ".btn{outline:none;}.btn:focus-visible{outline:2px solid rgba(0,0,0,0);}", ".btn{outline-style:hidden;}"):
   self.assertIn("FOCUS_VISIBLE_REQUIRED", g.audit_caliber_v21_bundle(b["spec"], good + "\n" + css_bad), css_bad)
  self.assertIn("NO_LEGACY_HEX:#FFB547", g.audit_caliber_v21_bundle(b["spec"], good + "\n.x{background:hsl(-324,100%,64%);}"))
  self.assertIn("NO_LEGACY_HEX:#FFB547", g.audit_caliber_v21_bundle(b["spec"], good + "\n.x{background:hsl(0.1turn,100%,64%);}"))
  self.assertIn("NO_LEGACY_HEX:#F2F7FC", g.audit_caliber_v21_bundle(b["spec"], good + "\n.x{background:rgb(2.42e2,2.47e2,2.52e2);}"))
  self.assertIn("NO_LEGACY_HEX:#005596", g.audit_design_md_taste("# ChaosVR\n#005596"))
  for rcss in (".bar{position:fixed;bottom:0;padding:env(safe-area-inset-bottom) 0 0 0;}", ".bar{position:fixed;bottom:0;padding-bottom:env(safe-area-inset-bottom);padding-bottom:0;}", ".bar{position:fixed;bottom:0;padding-bottom:calc(0 * env(safe-area-inset-bottom));}"):
   self.assertIn("MISSING_SAFE_AREA_INSET_BOTTOM", g.audit_responsive_and_launch_contracts(rcss, 1), rcss)
  # Comment-in-string cannot hide bad CSS
  self.assertIn("USE_100SVH_NOT_100VH", g.audit_caliber_v21_bundle(b["spec"], good + '\n.x{content:"/*";}.bad{height:100.0vh;}.y{content:"*/";}'))
  self.assertIn("NO_LEGACY_HEX:#FFB547", g.audit_caliber_v21_bundle(b["spec"], good + '\n.x{background:hsl(36,100%,64%);}'))
  self.assertIn("NO_LEGACY_HEX:#F2F7FC", g.audit_caliber_v21_bundle(b["spec"], good + '\n.x{background:rgb(242, 247, 252);}'))
  self.assertIn("NO_LEGACY_HEX:#005596", g.audit_caliber_v21_bundle({**b["spec"], "brand": "My \u200bChaos VR", "extra": "0xFF005596"}, good))
  self.assertIn("NO_LEGACY_HEX:#F2F7FC", g.audit_caliber_v21_bundle(b["spec"], good + "\n.x{color:#f2f7fc;}"))
  # Hover / reduced-motion / focus-visible bypasses
  self.assertIn("HOVER_GUARD", g.audit_caliber_v21_bundle(b["spec"], good + "\n@media(hover:hover),all{.c:hover{opacity:.5;}}"))
  self.assertIn("HOVER_GUARD", g.audit_caliber_v21_bundle(b["spec"], good + "\n.c:hover{@media(min-width:1px){color:red;}}"))
  self.assertIn("REDUCED_MOTION", g.audit_caliber_v21_bundle(b["spec"], ".a{color:red;}@media(prefers-reduced-motion:reduce){}"))
  self.assertIn("REDUCED_MOTION", g.audit_caliber_v21_bundle(b["spec"], ".a{color:red;}@media(prefers-reduced-motion:reduce){.a{transition-duration:400ms;}}"))
  self.assertIn("FOCUS_VISIBLE_REQUIRED", g.audit_caliber_v21_bundle(b["spec"], good + "\n.btn{outline:none;}.other:focus-visible{outline:2px solid blue;}"))
  self.assertIn("FOCUS_VISIBLE_REQUIRED", g.audit_caliber_v21_bundle(b["spec"], good + "\n.btn:focus-visible{outline:0px solid red;}"))
  self.assertIn("FOCUS_VISIBLE_REQUIRED", g.audit_caliber_v21_bundle(b["spec"], good + "\n.btn:focus-visible{outline:2px solid blue;outline:none;}"))
  self.assertNotIn("FOCUS_VISIBLE_REQUIRED", g.audit_caliber_v21_bundle(b["spec"], good + "\n.ring{outline:none;}.ring:focus-visible{box-shadow:0 0 0 2px #64748B;}"))
  # Scale(0) & layout anim & RTL
  for css_bad in (".a{transform:scale(.0);}", ".a{scale:0;}", ".a{transform:matrix(0,0,0,0,0,0);}"):
   self.assertIn("NO_SCALE_ZERO", g.audit_caliber_v21_bundle(b["spec"], good + css_bad), css_bad)
  for css_bad in (".a{transition:200ms ease;}", "@keyframes k{from{width:0;}to{width:9px;}}", ".a{transition:gap 100ms;}"):
   self.assertIn("NO_LAYOUT_ANIM", g.audit_caliber_v21_bundle(b["spec"], good + css_bad), css_bad)
  for css_bad in (".a{border-top-left-radius:4px;}", ".a{float:left;}", ".a{left:0;}"):
   self.assertIn("RTL_LOGICAL", g.audit_caliber_v21_bundle(b["spec"], good + css_bad), css_bad)
  # Prod strip tokens
  for css_bad in ("/* dialkit */", '.x{content:"impeccable.style";}', '.x{content:"__caliber_tuner__";}'):
   self.assertIn("DIALKIT_OR_TELEMETRY_PROD_STRIP", g.audit_caliber_v21_bundle(b["spec"], good + css_bad), css_bad)
  self.assertNotIn("DIALKIT_OR_TELEMETRY_PROD_STRIP", g.audit_caliber_v21_bundle(b["spec"], "/* dialkit */" + good, prod_build=False))
  # Schema strictness
  bad = json.loads(json.dumps(b["spec"]))
  bad["geometry"] = "bad"
  bad["launch"]["waterfall_depth"] = 5
  bad["components"][0]["name"] = "FakeComp"
  bad["components"][0]["states"] = ["default"]
  bad["components"][0]["primary_cta_count"] = 2
  bad["components"][0]["focus_visible_ring"] = False
  bad["components"][0]["min_hit"]["android_dp"] = True
  bad["motion_skills"][0]["name"] = "Bogus"
  bad["motion_skills"][0].pop("sync_feedback_ms")
  bad["motion_skills"][6]["duration_ms"] = 100
  errs = g.audit_caliber_v21_bundle(bad, good + '\n.z{content:"\u2014";}')
  for code in ("INVALID_GEOMETRY", "SEQUENTIAL_LAUNCH_WATERFALL_DEPTH:5", "MISSING_CALIBER_KIT_COMPONENTS", "STATE_COVERAGE:FakeComp", "HICKS_SINGLE_CTA:FakeComp", "FOCUS_RING:FakeComp", "FITTS_FLOOR:FakeComp:android_dp", "INVALID_SKILL_NAME:11:Bogus", "DOHERTY_SYNC_BUDGET:Bogus", "DOHERTY_BUDGET:FrequencyZeroGate", "NO_EM_DASH_IN_UI"):
   self.assertIn(code, errs)
  # Responsive & DESIGN.md
  for rcss in (".bar{position:fixed;inset:0;}", ".bar{position:fixed;}.bar{inset-block-end:0;}", ".bar{position:sticky;bottom:0.0px;--x:env(safe-area-inset-bottom);}", ".bar{position:fixed;.i{color:red;}bottom:0dvh;}"):
   self.assertIn("MISSING_SAFE_AREA_INSET_BOTTOM", g.audit_responsive_and_launch_contracts(rcss, 1), rcss)
  self.assertIn("INVALID_LAUNCH_WATERFALL_DEPTH:True", g.audit_responsive_and_launch_contracts(good, True))
  self.assertIn("DESIGN_MD_TOKEN_CAP", g.audit_design_md_taste("a," * 9999 + "a")[0])
  self.assertIn("DESIGN_MD_TOKEN_CAP", g.audit_design_md_taste("tok " * 5000)[0])
  self.assertIn("NO_LEGACY_HEX:#005596", g.audit_design_md_taste("# Chaos VR\n#005596"))

 def test_cli_and_emblem_constants(self) -> None:
  self.assertEqual(g.GREEN_LANTERN_EMBLEM["forbidden"], "#005596")
  with tempfile.TemporaryDirectory() as td:
   d = Path(td)
   b = sc.build_scaffold("ios", "Chaos VR")
   (d / "s.json").write_text(json.dumps(b["spec"]), encoding="utf-8")
   (d / "t.css").write_text(b["theme_css"], encoding="utf-8")
   (d / "DESIGN.md").write_text(b["design_md"], encoding="utf-8")
   self.assertEqual(g.main(["--spec", str(d / "s.json"), "--css", str(d / "t.css"), "--design-md", str(d / "DESIGN.md")]), 0)
   bad_s = dict(b["spec"], launch={"waterfall_depth": 4})
   (d / "s.json").write_text(json.dumps(bad_s), encoding="utf-8")
   self.assertEqual(g.main(["--spec", str(d / "s.json"), "--css", str(d / "t.css")]), 1)
   self.assertEqual(g.main(["--spec", str(d / "s.json"), "--css", str(d / "t.css"), "--depth", "0"]), 1)
   (d / "DESIGN.md").write_text("# App\n#005596\n", encoding="utf-8")
   (d / "s.json").write_text(json.dumps(b["spec"]), encoding="utf-8")
   self.assertEqual(g.main(["--spec", str(d / "s.json"), "--css", str(d / "t.css"), "--design-md", str(d / "DESIGN.md")]), 1)
   (d / "s.json").write_text("[]", encoding="utf-8")
   self.assertEqual(g.main(["--spec", str(d / "s.json"), "--css", str(d / "t.css")]), 1)
   self.assertEqual(sc.main(["--target", "desktop", "--out", str(d / "out")]), 0)

if __name__ == "__main__":
 unittest.main()
