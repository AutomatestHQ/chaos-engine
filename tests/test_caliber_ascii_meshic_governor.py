# SPDX-License-Identifier: MIT
"""Unit tests for Caliber ASCII banner & Meshic 9-effect governor."""
from __future__ import annotations
import re, struct, sys, unittest, zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "installer"))
sys.path.insert(0, str(ROOT / "addons" / "design-skills" / "scripts"))
import caliber_ascii_banner as banner
import caliber_ascii_meshic_governor as gov

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

class TestCaliberAsciiBanner(unittest.TestCase):
 def test_all_nine_brands_registered(self) -> None:
  self.assertEqual(len(banner.BRAND_PALETTES), 9)
  for nm in ("Chaos Engine", "SHAFT Engine", "Chaos Control", "Chaos Terminal", "Chaos Cut", "Chaos Hub", "Chaos VR", "Automatest", "One More Game"):
   self.assertIn(nm, banner.BRAND_PALETTES)

 def test_palettes_clean_and_shaft_moat(self) -> None:
  banner.assert_chaos_palette_clean()
  for b in banner.CHAOS_BRANDS:
   self.assertNotIn("#005596", {v.upper() for v in banner.BRAND_PALETTES[b].values()})
  for forbidden in banner.FORBIDDEN_SHAFT_HEXES:
   self.assertNotIn(forbidden, {v.upper() for v in banner.BRAND_PALETTES["SHAFT Engine"].values()})
  self.assertEqual(banner.verify_shaft_moat(), (True, 0))
  for bad_m in ((".",), ("." * 18,) * 20, ("v" * 18,) * 20):
   with self.assertRaises(ValueError): banner.verify_shaft_moat(bad_m)
  touch = list(banner.SHAFT_18X20_MOAT_MATRIX)
  touch[1] = "..vvvvvvs.ssssss.."
  self.assertEqual(banner.verify_shaft_moat(tuple(touch))[0], False)
  self.assertIn("SHAFT", banner.render_banner(banner.BannerConfig(brand="SHAFT Engine", columns=92, theme="light")))

 def test_tiers_and_clamping(self) -> None:
  for m in ("block", "chrome", "shade"):
   out = banner.render_banner(banner.BannerConfig(brand="Chaos Engine", columns=100, mode=m, stdout_is_tty=True))
   self.assertIn("tier=1", out); self.assertIn(f"mode={m}", out)
   self.assertTrue(all(len(ln) <= 99 for ln in _ANSI.sub("", out).splitlines()))
  out2 = banner.render_banner(banner.BannerConfig(brand="Chaos Terminal", columns=54, stdout_is_tty=True))
  self.assertIn("tier=2", out2)
  self.assertTrue(all(len(ln) <= 53 for ln in _ANSI.sub("", out2).splitlines()))
  out1n = banner.render_banner(banner.BannerConfig(brand="Automatest", columns=88, stdout_is_tty=True))
  self.assertTrue(all(len(ln) <= 87 for ln in _ANSI.sub("", out1n).splitlines()))
  cfg4 = banner.BannerConfig(brand="Chaos Engine", columns=80, stdout_is_tty=False, stdin_is_tty=False, has_dev_tty=True, colorterm="truecolor")
  self.assertEqual((banner.select_tier(cfg4), banner.detect_color_enabled(cfg4)), (4, True))
  self.assertIn("tier=4", banner.render_banner(cfg4))
  cfg_no_tty = banner.BannerConfig(brand="Chaos Engine", columns=80, stdout_is_tty=False, has_dev_tty=False, colorterm="truecolor")
  self.assertEqual((banner.select_tier(cfg_no_tty), banner.detect_color_enabled(cfg_no_tty)), (5, False))
  for cols in (1, 2, 10, 53):
   cfg3 = banner.BannerConfig(brand="Chaos Engine", columns=cols, stdout_is_tty=True)
   o3 = banner.render_banner(cfg3)
   self.assertEqual(banner.select_tier(cfg3), 3)
   self.assertTrue(all(len(ln) <= max(1, cols - 1) for ln in _ANSI.sub("", o3).splitlines()))
  for kw in ({"screen_reader": True}, {"no_color": True}, {"ci": True}, {"term": "dumb"}):
   o = banner.render_banner(banner.BannerConfig(brand="Chaos Engine", **kw))
   self.assertIn("tier=5", o); self.assertNotIn("\x1b[", o)

 def test_dec_2026_and_validation(self) -> None:
  ok = banner.render_banner(banner.BannerConfig(brand="Chaos Engine", columns=96, animate=True, animation_duration_s=0.8))
  self.assertTrue(ok.startswith(banner.DEC_SYNC_START) and ok.endswith(banner.DEC_SYNC_END))
  no = banner.render_banner(banner.BannerConfig(brand="Chaos Engine", columns=96, animate=True, animation_duration_s=1.5))
  self.assertNotIn(banner.DEC_SYNC_START, no)
  for bad in (banner.BannerConfig(columns=0), banner.BannerConfig(columns=True), banner.BannerConfig(brand="Unknown"), banner.BannerConfig(animation_duration_s=float("nan")), banner.BannerConfig(term=None)):
   with self.assertRaises(ValueError): banner.render_banner(bad)
  with self.assertRaises(ValueError): banner.select_tier(banner.BannerConfig(columns=0))
  with self.assertRaises(ValueError): banner.detect_color_enabled(banner.BannerConfig(term=None))
  self.assertEqual(banner.select_tier(banner.config_from_env(env={"NO_COLOR": "1"})), 5)
  self.assertFalse(banner.config_from_env(env={"NO_COLOR": ""}).no_color)
  self.assertEqual(banner.config_from_env(env={"COLUMNS": "120"}).columns, 120)
  self.assertEqual(banner.select_tier(banner.config_from_env(env={"TERM": " dumb "})), 5)
  self.assertEqual(banner.select_tier(banner.config_from_env(env={"TERM": ""})), 5)
  self.assertEqual(banner.select_tier(banner.config_from_env(env={"CI": "true"})), 5)
  class _Broken:
   def isatty(self) -> bool: raise ValueError("closed")
  self.assertFalse(banner._safe_isatty(_Broken()))
  self.assertFalse(banner._safe_isatty(None))

class TestMeshicGovernor(unittest.TestCase):
 def test_effects_svg_and_injection_guards(self) -> None:
  self.assertEqual(len(gov.ALL_EFFECTS), 9)
  class _SubInt(int):
   def __str__(self) -> str: return '1" onload="x'
  for e in gov.ALL_EFFECTS:
   svg, st = gov.compile_svg_compound(e, cols=40, rows=24, cell_size=8)
   self.assertIn("<path fill=", svg); self.assertGreater(int(st["active_cells"]), 0)
   self.assertGreater(float(st["reduction_pct"]), 94.0); self.assertLessEqual(int(st["compound_nodes"]), 2)
  self.assertNotIn("<rect ", gov.compile_svg_compound("ascii_grid", cols=1, rows=1, bg_hex=None)[0])
  self.assertEqual(gov.compile_svg_compound("ascii_grid", cols=1, rows=1)[1]["active_cells"], 1)
  self.assertIn("a0.45,0.45", gov.compile_svg_compound("halftone_dots", cols=1, rows=1, cell_size=1)[0])
  for kw in ({"fg_hex": 'red" onload="x'}, {"fg_hex": "#FF5722\n"}, {"bg_hex": "bad"}, {"cols": 0}, {"cols": True}, {"cols": _SubInt(4)}, {"rows": 999}):
   with self.assertRaises(ValueError): gov.compile_svg_compound("ascii_grid", **kw)
  with self.assertRaises(ValueError): gov.compile_svg_compound("bogus")
  with self.assertRaises(ValueError): gov.render_ansi_preview("bogus")

 def test_png_crc_wcag_firewall_preview(self) -> None:
  png = gov.render_rgba_png("ordered_dither", width=24, height=24, transparent_bg=True)
  self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
  pos = 8; ihdr = idat = b""
  while pos < len(png):
   ln = struct.unpack(">I", png[pos:pos+4])[0]; ct = png[pos+4:pos+8]; data = png[pos+8:pos+8+ln]
   crc = struct.unpack(">I", png[pos+8+ln:pos+12+ln])[0]
   self.assertEqual(crc, zlib.crc32(ct + data) & 0xFFFFFFFF)
   if ct == b"IHDR": ihdr = data
   elif ct == b"IDAT": idat += data
   pos += 12 + ln
  self.assertEqual(struct.unpack(">IIBB", ihdr[:10]), (24, 24, 8, 6))
  self.assertEqual(len(zlib.decompress(idat)), 24 * (1 + 24 * 4))
  self.assertEqual(png[-8:], b"IEND\xaeB`\x82")
  opaque = gov.render_rgba_png("ascii_grid", width=2, height=2, transparent_bg=False, tone=gov.ToneControls(threshold=1.0))
  self.assertIn(b"\x12\x12\x12\xff", zlib.decompress(opaque[41:-16]))
  self.assertGreaterEqual(gov.wcag_contrast_ratio("#FFFFFF", "#00335C"), 12.0)
  self.assertGreaterEqual(gov.wcag_contrast_ratio("#18181B", "#FFFFFF"), 15.0)
  bad_toks = ["hpjansson/chafa", "meshic.app", "meshic/app", "big.flf", "big. flf", "G\u200bPL-3.0", "GPLv3", "LGPLv2.1", "G-P-L-3.0", "G:P:L", "G,P,L", "G\\P\\L", "G+P+L", "G;P;L", "G|P|L", "G~P~L", "ch\u0307afa", "\u0441hafa", "\u0421hafa", "G\u0420L-3.0", "M\u0415SH\u0406C", "\u0421C-BY-SA", "PYF\u0406GLET", "ch\u03b1fa", "meshic\u3002app", "pyfiglet", "CC-BY-SA-4.0", "MIT"]
  ok_fw, viol_fw = gov.audit_license_firewall(bad_toks)
  self.assertFalse(ok_fw); self.assertEqual(len(viol_fw), len(bad_toks) - 1)
  self.assertEqual(gov.audit_license_firewall(frozenset({"oh-my-logo MIT", "dither MIT", "CC0-1.0"})), (True, []))
  self.assertEqual(gov.audit_license_firewall("bad")[0], False)
  lines = gov.render_ansi_preview("starburst", cols=20, rows=10).splitlines()
  self.assertEqual((len(lines), all(len(l) == 20 for l in lines)), (10, True))
  self.assertAlmostEqual(gov.apply_tone(0.2, gov.ToneControls(invert=True)), 0.8)
  for bad_t in (gov.ToneControls(gamma=0.0), gov.ToneControls(gamma=1e-300), gov.ToneControls(gamma=-1.0), gov.ToneControls(contrast=-1.0), gov.ToneControls(brightness=2.0), gov.ToneControls(threshold=1.5), gov.ToneControls(invert=1)):
   with self.assertRaises(ValueError): gov.apply_tone(0.5, bad_t)
  with self.assertRaises(ValueError): gov.render_rgba_png("ascii_grid", width=999, height=1)
  with self.assertRaises(ValueError): gov.render_rgba_png("ascii_grid", width=2, height=2, transparent_bg=1)
  with self.assertRaises(ValueError): gov.apply_tone(float("nan"), gov.ToneControls())

if __name__ == "__main__": unittest.main()
