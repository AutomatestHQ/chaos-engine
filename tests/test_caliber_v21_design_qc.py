# SPDX-License-Identifier: MIT
"""Real CLI/subprocess E2E tests for Caliber v2.1 Design-QC addon enforcement (#1456)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESIGN_QC = ROOT / "addons" / "design-qc" / "scripts" / "design_qc.py"
CALIBER_CLI = ROOT / "addons" / "design-qc" / "scripts" / "caliber_v21_qc.py"

sys.path.insert(0, str(ROOT / "addons" / "design-qc" / "scripts"))
sys.path.insert(0, str(ROOT / "addons" / "design-skills" / "scripts"))
import caliber_v21_qc as qc_mod
import caliber_v2_motion_and_component_governor as gov_mod

COMPLIANT_HTML = """<!doctype html>
<html lang="en">
<head>
<style>
:root {
 --bg: #0F172A;
 --border-interactive: #64748B;
 --font-sans: "IBM Plex Sans", sans-serif;
 --font-mono: "IBM Plex Mono", monospace;
}
@media (prefers-color-scheme: light) {
 :root { --bg: #FFFFFF; --border-interactive: #526378; }
}
body { background: var(--bg); font-family: var(--font-sans); min-height: 100svh; text-align: start; }
.cta { transition: transform 180ms ease-out, opacity 180ms ease-out; margin-inline-start: 16px; }
.cta:focus-visible { outline: 2px solid var(--border-interactive); }
@media (prefers-reduced-motion: reduce) {
 .cta { transition-duration: 0ms; }
}
</style>
</head>
<body>
 <picture>
  <source media="(prefers-color-scheme: dark)" srcset="chaos-lockup-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="chaos-lockup-light.svg">
  <img src="chaos-lockup-light.svg" alt="Chaos Engine" width="320" height="72">
 </picture>
 <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><rect width="24" height="24" fill="#0F172A"/></svg>
</body>
</html>
"""

COMPLIANT_SVG = (
 '<svg xmlns="http://www.w3.org/2000/svg" data-geometry="caliber-v1" '
 'viewBox="0 0 240 240" width="240" height="240">'
 '<rect width="240" height="240" fill="#0F172A"/>'
 '<path d="M40 40 H200 V200 H40 Z" fill="#C4162A"/>'
 "</svg>\n"
)

COMPLIANT_KOTLIN = """package com.automatest.chaoscontrol.ui
val darkCanvas = Color(0xFF0F172A)
val darkFocusBorder = Color(0xFF64748B)
val lightFocusBorder = Color(0xFF526378)
val chaosDarkCta = Color(0xFFE11D48)
fun PulseButton(reducedMotion: Boolean) {
 val alpha = animateFloatAsState(if (reducedMotion) 1f else 0.92f)
}
"""

COMPLIANT_SPEC = {
 "brand": "Chaos Control",
 "tokens": {
  "dark": {"canvas": "#0F172A", "border": "#64748B"},
  "light": {"canvas": "#FFFFFF", "border": "#526378"},
 },
 "motion_primitives": [
  {"name": "ConfirmPulse", "duration_ms": 220, "sync_feedback_ms": 60, "reduced_motion_ms": 0, "rtl_logical": True},
  {"name": "SharedElementMorph", "duration_ms": 320, "sync_feedback_ms": 80, "reduced_motion_ms": 0, "rtl_logical": True},
  {"name": "OpticalIconSwap", "duration_ms": 180, "sync_feedback_ms": 50, "reduced_motion_ms": 0, "rtl_logical": True},
 ],
}


def _run_cli(script: Path, args: list[str]) -> tuple[int, dict]:
 proc = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, check=False)
 payload = json.loads(proc.stdout) if proc.stdout.strip() else {}
 return proc.returncode, payload


class TestCaliberV21DesignQcE2E(unittest.TestCase):
 def test_canonical_constants(self) -> None:
  self.assertEqual(len(qc_mod.LEGACY_33_HEXES), 33)
  self.assertEqual(len(set(qc_mod.LEGACY_33_HEXES)), 33)
  self.assertEqual(len(gov_mod.LEGACY_33_HEXES), 33)
  self.assertIn("#" + "E11D48", qc_mod.LEGACY_33_HEXES)
  self.assertEqual(
   set(qc_mod.STRICT_6_TOKENS.values()),
   {"#0F172A", "#FFFFFF", "#00335C", "#005596", "#C4162A", "#526378"},
  )
  self.assertGreaterEqual(qc_mod.contrast_ratio("#64748B", "#0F172A"), 3.0)
  self.assertLess(qc_mod.contrast_ratio("#526378", "#0F172A"), 3.0)
  self.assertGreaterEqual(qc_mod.contrast_ratio("#526378", "#FFFFFF"), 3.0)

 def test_e2e_compliant_caliber_v21_fixtures_exit_zero(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   d = Path(td)
   (d / "page.html").write_text(COMPLIANT_HTML, encoding="utf-8")
   (d / "chaos-lockup-dark.svg").write_text(COMPLIANT_SVG, encoding="utf-8")
   (d / "ChaosScreen.kt").write_text(COMPLIANT_KOTLIN, encoding="utf-8")
   spec = d / "motion-spec.json"
   spec.write_text(json.dumps(COMPLIANT_SPEC), encoding="utf-8")

   code, data = _run_cli(DESIGN_QC, ["caliber", str(d), "--brand", "chaos", "--spec", str(spec)])
   self.assertEqual(code, 0, data)
   self.assertEqual(data["status"], "pass")
   self.assertEqual(data["hits"], [])

   code2, data2 = _run_cli(CALIBER_CLI, [str(d), "--brand", "chaos", "--spec", str(spec)])
   self.assertEqual(code2, 0, data2)
   self.assertEqual(data2["status"], "pass")

 def test_e2e_all_33_banned_hexes_and_scoped_e11d48(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   d = Path(td)
   for idx, hx in enumerate(qc_mod.LEGACY_33_HEXES):
    f = d / f"bad_{idx}.css"
    f.write_text(f':root {{ --font-sans: "IBM Plex Sans", sans-serif; color: {hx}; }}\n', encoding="utf-8")
    code, data = _run_cli(DESIGN_QC, ["caliber", str(f), "--brand", "chaos"])
    self.assertEqual(code, 1, (hx, data))
    self.assertIn(f"banned-legacy-hex:{hx}", data["rules_triggered"])

   # rgb(), hsl(), and Kotlin 0xFF forms caught
   f_enc = d / "encoded.css"
   f_enc.write_text(".x { color: rgb(6, 8, 13); background: hsl(36, 100%, 64%); }\n", encoding="utf-8")
   code, data = _run_cli(DESIGN_QC, ["caliber", str(f_enc)])
   self.assertEqual(code, 1)
   self.assertIn("banned-legacy-hex:#06080D", data["rules_triggered"])
   self.assertIn("banned-legacy-hex:#FFB547", data["rules_triggered"])

   # Scoped #E11D48 rejected in SVG, XML, Shaft Kotlin, and ChaosHub Kotlin
   svg_e11 = d / "mark.svg"
   svg_e11.write_text(COMPLIANT_SVG.replace("#C4162A", "#" + "E11D48"), encoding="utf-8")
   c_svg, d_svg = _run_cli(DESIGN_QC, ["caliber", str(svg_e11), "--brand", "chaos"])
   self.assertEqual(c_svg, 1)
   self.assertIn("banned-legacy-hex:#" + "E11D48", d_svg["rules_triggered"])

   xml_e11 = d / "ic_launcher.xml"
   xml_e11.write_text('<vector><path android:fillColor="#' + 'E11D48"/></vector>\n', encoding="utf-8")
   c_xml, _ = _run_cli(DESIGN_QC, ["caliber", str(xml_e11), "--brand", "chaos"])
   self.assertEqual(c_xml, 1)

   shaft_kt = d / "ShaftCta.kt"
   shaft_kt.write_text(COMPLIANT_KOTLIN, encoding="utf-8")
   c_sh, d_sh = _run_cli(DESIGN_QC, ["caliber", str(shaft_kt), "--brand", "shaft"])
   self.assertEqual(c_sh, 1)
   self.assertIn("banned-legacy-hex:#" + "E11D48", d_sh["rules_triggered"])

   hub_kt = d / "chaos-hub-cta.kt"
   hub_kt.write_text(COMPLIANT_KOTLIN, encoding="utf-8")
   c_hub, d_hub = _run_cli(DESIGN_QC, ["caliber", str(hub_kt), "--brand", "chaos"])
   self.assertEqual(c_hub, 1)
   self.assertIn("banned-legacy-hex:#" + "E11D48", d_hub["rules_triggered"])

 def test_e2e_brand_partition_and_obsidian_dark_slab(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   d = Path(td)
   chaos_css = d / "chaos.css"
   chaos_css.write_text("@media (prefers-color-scheme: dark) { body { background: #00335C; color: #005596; } }\n", encoding="utf-8")
   code, data = _run_cli(DESIGN_QC, ["caliber", str(chaos_css), "--brand", "chaos"])
   self.assertEqual(code, 1)
   self.assertIn("partition-chaos-sapphire", data["rules_triggered"])
   self.assertIn("obsidian-first-dark-slab", data["rules_triggered"])

   shaft_svg = d / "shaft-symbol-dark.svg"
   shaft_svg.write_text(
    '<svg xmlns="http://www.w3.org/2000/svg" data-geometry="caliber-v1" viewBox="0 0 100 100" width="100" height="100">'
    '<rect width="100%" height="100%" fill="#00335C"/>'
    '<path d="M10 10 H90 V90 H10 Z" fill="#C4162A" stroke="#526378"/></svg>\n',
    encoding="utf-8",
   )
   code, data = _run_cli(DESIGN_QC, ["caliber", str(shaft_svg), "--brand", "shaft"])
   self.assertEqual(code, 1)
   self.assertIn("partition-shaft-garnet", data["rules_triggered"])
   self.assertIn("partition-shaft-titanium", data["rules_triggered"])
   self.assertIn("obsidian-first-dark-slab", data["rules_triggered"])

   auto_css = d / "automatest.css"
   auto_css.write_text(".badge { color: #526378; }\n", encoding="utf-8")
   code, data = _run_cli(DESIGN_QC, ["caliber", str(auto_css), "--brand", "automatest"])
   self.assertEqual(code, 1)
   self.assertIn("partition-automatest-titanium", data["rules_triggered"])

 def test_e2e_wcag_sc_1411_and_focus_visible(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   d = Path(td)
   dark_bad = d / "dark-focus.css"
   dark_bad.write_text(
    ":root { --bg: #0F172A; --border-interactive: #526378; }\n"
    ".btn { outline: none; }\n",
    encoding="utf-8",
   )
   code, data = _run_cli(DESIGN_QC, ["caliber", str(dark_bad)])
   self.assertEqual(code, 1)
   self.assertIn("wcag-sc-1-4-11-focus-contrast", data["rules_triggered"])
   self.assertIn("wcag-focus-visible-missing", data["rules_triggered"])

   light_bad = d / "light-focus.css"
   light_bad.write_text(":root { --bg: #FFFFFF; } .btn:focus-visible { outline: 2px solid #CBD5E1; }\n", encoding="utf-8")
   code, data = _run_cli(DESIGN_QC, ["caliber", str(light_bad)])
   self.assertEqual(code, 1)
   self.assertIn("wcag-sc-1-4-11-focus-contrast", data["rules_triggered"])

   kt_bad = d / "DarkTheme.kt"
   kt_bad.write_text("val darkFocusBorder = Color(0xFF526378)\n", encoding="utf-8")
   code, data = _run_cli(DESIGN_QC, ["caliber", str(kt_bad)])
   self.assertEqual(code, 1)
   self.assertIn("wcag-sc-1-4-11-focus-contrast", data["rules_triggered"])

 def test_e2e_disney12_motion_reduced_motion_and_typography(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   d = Path(td)
   bad_css = d / "motion-bad.css"
   bad_css.write_text(
    "body { font-family: Inter, sans-serif; height: 100vh; margin-left: 8px; }\n"
    ".card { transition: all 220ms ease-in; transform: scale(0); }\n",
    encoding="utf-8",
   )
   code, data = _run_cli(DESIGN_QC, ["caliber", str(bad_css)])
   self.assertEqual(code, 1)
   for rule in (
    "missing-prefers-reduced-motion",
    "disney-no-scale-zero",
    "disney-no-layout-anim",
    "disney-no-ease-in",
    "rtl-logical-violation",
    "viewport-use-100svh",
    "typography-missing-ibm-plex",
   ):
    self.assertIn(rule, data["rules_triggered"], (rule, data))

   bad_kt = d / "NoReduced.kt"
   bad_kt.write_text("val alpha = animateFloatAsState(1f)\n", encoding="utf-8")
   code, data = _run_cli(DESIGN_QC, ["caliber", str(bad_kt)])
   self.assertEqual(code, 1)
   self.assertIn("missing-prefers-reduced-motion", data["rules_triggered"])

   bad_spec = d / "bad-motion.json"
   bad_spec.write_text(
    json.dumps({
     "tokens": {"dark": {"canvas": "#0F172A", "border": "#526378"}},
     "motion_primitives": [
      {"name": "ConfirmPulse", "duration_ms": 600, "reduced_motion_ms": 120, "rtl_logical": False},
      {"name": "SharedElementMorph", "duration_ms": 200, "reduced_motion_ms": 0, "rtl_logical": True},
     ],
    }),
    encoding="utf-8",
   )
   code, data = _run_cli(DESIGN_QC, ["caliber", str(bad_spec)])
   self.assertEqual(code, 1)
   for rule in (
    "motion-reduced-motion-nonzero",
    "motion-rtl-logical-false",
    "motion-doherty-budget",
    "motion-missing-primitive",
    "wcag-sc-1-4-11-focus-contrast",
   ):
    self.assertIn(rule, data["rules_triggered"], (rule, data))

 def test_e2e_zero_cls_picture_and_svg_dimensions(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   d = Path(td)
   bad_html = d / "cls.html"
   bad_html.write_text(
    '<picture><source media="(prefers-color-scheme: dark)" srcset="logo-dark.svg">'
    '<img src="logo-light.svg" alt="Logo"></picture>'
    '<svg viewBox="0 0 24 24"><rect width="24" height="24"/></svg>\n',
    encoding="utf-8",
   )
   code, data = _run_cli(DESIGN_QC, ["caliber", str(bad_html)])
   self.assertEqual(code, 1)
   self.assertIn("zero-cls-picture-missing-dims", data["rules_triggered"])
   self.assertIn("zero-cls-dual-theme-incomplete", data["rules_triggered"])
   self.assertIn("zero-cls-svg-missing-dims", data["rules_triggered"])

   unsized_svg = d / "chaos-lockup-light.svg"
   unsized_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>\n', encoding="utf-8")
   code, data = _run_cli(DESIGN_QC, ["caliber", str(unsized_svg)])
   self.assertEqual(code, 1)
   self.assertIn("zero-cls-svg-missing-dims", data["rules_triggered"])
   self.assertIn("zero-cls-svg-missing-viewbox", data["rules_triggered"])
   self.assertIn("svg-missing-caliber-geometry", data["rules_triggered"])
   self.assertIn("svg-unsafe-content", data["rules_triggered"])

 def test_e2e_usage_errors_waivers_and_unslop_33_hex(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   d = Path(td)
   code, data = _run_cli(DESIGN_QC, ["caliber", str(d / "does-not-exist.css")])
   self.assertEqual(code, 2)
   self.assertEqual(data["status"], "error")

   real = d / "ok.css"
   real.write_text(":root { --bg: #0F172A; }\n", encoding="utf-8")
   sym = d / "escape.css"
   sym.symlink_to(real)
   code, _ = _run_cli(DESIGN_QC, ["caliber", str(sym)])
   self.assertEqual(code, 2)

   waived = d / "waived.css"
   waived.write_text("body { font-family: Arial, sans-serif; } /* design-qc: allow */\n", encoding="utf-8")
   code, data = _run_cli(DESIGN_QC, ["caliber", str(waived)])
   self.assertEqual(code, 0, data)

   # Verify design_qc.py unslop and design-skills governor also enforce the 33-hex blocklist
   hex_css = d / "legacy.css"
   hex_css.write_text(".x { color: #" + "06080D; border-color: #" + "E11D48; }\n", encoding="utf-8")
   c_un, d_un = _run_cli(DESIGN_QC, ["unslop", str(hex_css)])
   self.assertEqual(c_un, 1, d_un)
   self.assertTrue(any("legacy-caliber-palette" in h for h in d_un["hits"]), d_un)

   self.assertIn("NO_LEGACY_HEX:#" + "06080D", gov_mod.audit_design_md_taste("# App\n#" + "06080D"))
   self.assertIn("NO_LEGACY_HEX:#" + "E11D48", gov_mod.audit_design_md_taste("# App\n#" + "E11D48"))

 def test_e2e_r1_adversarial_regressions(self) -> None:
  e11 = "#" + "E11D48"
  with tempfile.TemporaryDirectory() as td:
   d = Path(td)
   # 1. Android 8-digit #AARRGGBB & Kotlin 0x...L
   xml8 = d / "colors.xml"
   xml8.write_text("\n".join([
    "<resources>",
    f' <color name="a">#FF{e11[1:]}</color>',
    ' <color name="b">#FF06080D</color>',
    "</resources>\n",
   ]), encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(xml8), "--brand", "chaos"])
   self.assertEqual(c, 1)
   self.assertIn(f"banned-legacy-hex:{e11}", dat["rules_triggered"])
   self.assertIn("banned-legacy-hex:#06080D", dat["rules_triggered"])
   ktl = d / "LongHex.kt"
   ktl.write_text("val old = 0xFF06080DL\n", encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(ktl)])
   self.assertEqual(c, 1)
   self.assertIn("banned-legacy-hex:#06080D", dat["rules_triggered"])

   # 2. Dual-theme dark-default CSS still catches #526378 dark border + rgb(0,0,0) focus-visible pass
   dual = d / "dual.css"
   dual.write_text(
    ":root { --bg: #0F172A; --border-interactive: #526378; }\n"
    "@media (prefers-color-scheme: light) { :root { --bg: #FFFFFF; --border-interactive: #526378; } }\n"
    ".btn { outline: none; } .btn:focus-visible { outline: 2px solid rgb(0, 0, 0); }\n",
    encoding="utf-8",
   )
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(dual)])
   self.assertEqual(c, 1)
   self.assertIn("wcag-sc-1-4-11-focus-contrast", dat["rules_triggered"])
   self.assertNotIn("wcag-focus-visible-missing", dat["rules_triggered"])

   # 3. Symlink inside .venv skipped + spec inside target deduplicated & malformed JSON exits 1
   proj = d / "proj"
   (proj / ".venv" / "bin").mkdir(parents=True)
   (proj / ".venv" / "bin" / "py").symlink_to(sys.executable)
   (proj / "ok.css").write_text(":root { --bg: #0F172A; }\n", encoding="utf-8")
   sp = proj / "spec.json"
   sp.write_text(json.dumps(COMPLIANT_SPEC), encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(proj), "--brand", "chaos", "--spec", str(sp)])
   self.assertEqual(c, 0, dat)
   self.assertEqual(dat["files"], 2)
   bad_sp = d / "broken.json"
   bad_sp.write_text("{not-json", encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(proj / "ok.css"), "--spec", str(bad_sp)])
   self.assertEqual(c, 1)
   self.assertIn("invalid-json", dat["rules_triggered"])

   # 4. Inline SVG security + JSX numeric dims + DOCTYPE + malformed viewBox
   jsx = d / "Hero.tsx"
   jsx.write_text("\n".join([
    "<picture>",
    ' <source media="(prefers-color-scheme: dark)" srcset="d.svg"/>',
    ' <source media="(prefers-color-scheme: light)" srcset="l.svg"/>',
    ' <img src="l.svg" width={320} height={72}/>',
    "</picture>",
    "<svg width={24} height={24}>",
    ' <rect width="24" height="24"/>',
    "</svg>\n",
   ]), encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(jsx)])
   self.assertEqual(c, 0, dat)
   xss_html = d / "xss.html"
   xss_html.write_text("\n".join([
    '<svg width="24" height="24">',
    " <script>alert(1)</script>",
    "</svg>\n",
   ]), encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(xss_html)])
   self.assertEqual(c, 1)
   self.assertIn("svg-unsafe-content", dat["rules_triggered"])
   doc_svg = d / "dt.svg"
   doc_svg.write_text("\n".join([
    "<!DOCTYPE svg>",
    '<svg width="10" height="10" viewBox="0 0 10 10"></svg>\n',
   ]), encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(doc_svg)])
   self.assertEqual(c, 1)
   self.assertIn("svg-unsafe-content", dat["rules_triggered"])
   bad_vb = d / "badvb.svg"
   bad_vb.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 abc def"></svg>\n', encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(bad_vb)])
   self.assertEqual(c, 1)
   self.assertIn("svg-invalid-xml", dat["rules_triggered"])

   # 5. Disney 12 / RTL / JSON null / parent-dir brand path / Kotlin comment bypass
   dis = d / "dis.css"
   dis.write_text(".a { transform: scale(1, 0); transition: 200ms ease-out; left: 0; font-family: 'Not IBM Plex Sans Fake'; }\n", encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(dis)])
   self.assertEqual(c, 1)
   for rule in ("disney-no-scale-zero", "disney-no-layout-anim", "rtl-logical-violation", "typography-missing-ibm-plex"):
    self.assertIn(rule, dat["rules_triggered"], (rule, dat))
   null_j = d / "nullm.json"
   null_j.write_text('{"motion_primitives": null}\n', encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(null_j)])
   self.assertEqual(c, 1)
   self.assertIn("motion-invalid-spec", dat["rules_triggered"])
   brand_parent = d / "brand-workspace"
   brand_parent.mkdir()
   ok_kt = brand_parent / "ChaosCta.kt"
   ok_kt.write_text(COMPLIANT_KOTLIN, encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(ok_kt), "--brand", "chaos"])
   self.assertEqual(c, 0, dat)
   cmt_kt = d / "CommentOnly.kt"
   cmt_kt.write_text("// TODO reducedMotion\nval a = animateFloatAsState(1f)\nval darkFocusBorder: Color = Color(0xFF526378)\n", encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(cmt_kt)])
   self.assertEqual(c, 1)
   self.assertIn("missing-prefers-reduced-motion", dat["rules_triggered"])
   self.assertIn("wcag-sc-1-4-11-focus-contrast", dat["rules_triggered"])

 def test_e2e_r2_adversarial_regressions(self) -> None:
  e11 = "#" + "E11D48"
  with tempfile.TemporaryDirectory() as td:
   d = Path(td)
   # 1. Self-closing <svg/>, nested <svg><svg></svg><script>, XML processing instruction
   sc_html = d / "selfclose.html"
   sc_html.write_text('<svg viewBox="0 0 24 24" />\n', encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(sc_html)])
   self.assertEqual(c, 1)
   self.assertIn("zero-cls-svg-missing-dims", dat["rules_triggered"])
   nest_html = d / "nested.html"
   nest_html.write_text("\n".join([
    '<svg width="24" height="24">',
    ' <svg width="10" height="10"></svg>',
    " <script>alert(1)</script>",
    "</svg>\n",
   ]), encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(nest_html)])
   self.assertEqual(c, 1)
   self.assertIn("svg-unsafe-content", dat["rules_triggered"])
   pi_svg = d / "pi.svg"
   pi_svg.write_text("\n".join([
    '<?xml-stylesheet type="text/xsl" href="https://evil.example/x.xsl"?>',
    '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 10 10"></svg>\n',
   ]), encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(pi_svg)])
   self.assertEqual(c, 1)
   self.assertIn("svg-unsafe-content", dat["rules_triggered"])

   # 2. Light-default + dark-media SC 1.4.11 + class-only dual-theme + double-ring box-shadow pass + hyphenated .dark-btn pass
   ld = d / "ld.css"
   ld.write_text(
    ":root { --bg: #FFFFFF; --border-interactive: #526378; }\n"
    "@media (prefers-color-scheme: dark) { :root { --bg: #0F172A; } }\n",
    encoding="utf-8",
   )
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(ld)])
   self.assertEqual(c, 1)
   self.assertIn("wcag-sc-1-4-11-focus-contrast", dat["rules_triggered"])
   ok_hyphen = d / "hyphen.css"
   ok_hyphen.write_text(".dark-btn { background: #00335C; }\n", encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(ok_hyphen)])
   self.assertEqual(c, 0, dat)
   ok_ring = d / "ring.css"
   ok_ring.write_text(
    ":root { --bg: #0F172A; }\n"
    ".btn { outline: none; transition: 150ms transform ease-out; }\n"
    ".btn:focus-visible { box-shadow: 0 0 0 2px #0F172A, 0 0 0 4px #64748B; }\n"
    "@media (prefers-reduced-motion: reduce) { .btn { transition-duration: 0ms; } }\n",
    encoding="utf-8",
   )
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(ok_ring)])
   self.assertEqual(c, 0, dat)

   # 3. Scoped #E11D48 CamelCase ChaosHubCta.kt + light block + Python // floor div + # comment
   for nm, body in (
    ("ChaosHubCta.kt", COMPLIANT_KOTLIN),
    ("LightTheme.kt", f"val darkBg = Color(0xFF0F172A)\nval lightTheme = LightColors(primary = Color(0xFF{e11[1:]}))\n"),
   ):
    p = d / nm
    p.write_text(body, encoding="utf-8")
    c, dat = _run_cli(DESIGN_QC, ["caliber", str(p), "--brand", "chaos"])
    self.assertEqual(c, 1, (nm, dat))
    self.assertIn(f"banned-legacy-hex:{e11}", dat["rules_triggered"])
   py_bad = d / "app.py"
   py_bad.write_text("# reducedMotion\nx = 10 // 2; dark_focus_border = '#526378'\nval = animateFloatAsState(1)\n", encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(py_bad)])
   self.assertEqual(c, 1)
   self.assertIn("wcag-sc-1-4-11-focus-contrast", dat["rules_triggered"])
   self.assertIn("missing-prefers-reduced-motion", dat["rules_triggered"])

   # 4. :not(:focus-visible) bypass, transitive var() typography, Kotlin UL + governor UL
   not_css = d / "notfv.css"
   not_css.write_text(
    ":root { --ui: Inter, sans-serif; }\n"
    "body { font-family: var(--ui); }\n"
    ".btn { outline: none; }\n"
    ".btn:not(:focus-visible) { outline: 2px solid #64748B; }\n",
    encoding="utf-8",
   )
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(not_css)])
   self.assertEqual(c, 1)
   self.assertIn("wcag-focus-visible-missing", dat["rules_triggered"])
   self.assertIn("typography-missing-ibm-plex", dat["rules_triggered"])
   self.assertIn("NO_LEGACY_HEX:#06080D", gov_mod.audit_design_md_taste("# App\n0xFF06_080DUL"))

   # 5. Media `, all` bypass + non-dict --spec + auto brand under unrelated parent dir
   m_all = d / "mall.css"
   m_all.write_text(".x { transition: transform 180ms ease-out; }\n@media screen and (prefers-reduced-motion: reduce), all { .x { transition-duration: 0ms; } }\n", encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(m_all)])
   self.assertEqual(c, 1)
   self.assertIn("missing-prefers-reduced-motion", dat["rules_triggered"])
   arr_sp = d / "arr.json"
   arr_sp.write_text("[]\n", encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(ok_ring), "--spec", str(arr_sp)])
   self.assertEqual(c, 1)
   self.assertIn("motion-invalid-spec", dat["rules_triggered"])
   auto_dir = d / "brand-repo"
   auto_dir.mkdir()
   auto_kt = auto_dir / "ChaosPanel.kt"
   auto_kt.write_text(COMPLIANT_KOTLIN, encoding="utf-8")
   c, dat = _run_cli(DESIGN_QC, ["caliber", str(auto_kt)])
   self.assertEqual(c, 0, dat)


if __name__ == "__main__":
 unittest.main()
