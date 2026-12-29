# SPDX-License-Identifier: MIT
import importlib.util as u, math, pathlib as p, unittest
_s = u.spec_from_file_location("rcg", p.Path(__file__).resolve().parents[1] / "addons/design-skills/scripts/raea_cleanroom_render_governor.py")
rcg = u.module_from_spec(_s); _s.loader.exec_module(rcg)

class T(unittest.TestCase):
  def test_firewall(self):
    self.assertTrue(rcg.audit_firewall({"d": ["ChaosCut", "VISA-1.0", "notraea.io"]})["ok"])
    self.assertEqual(len(rcg.audit_firewall("shinyobjectz/raea raea.io/bug ~/.claude/skills/raea stable-audio-open")["blocked"]), 4)
    self.assertEqual(len(rcg.audit_firewall(iter(["FSL-1.1-ALv2", "raea\nmake\tsao", "raea.io/cloud", "$HOME/.claude/skills/raea"]))["blocked"]), 4)
    self.assertIn("fsl", rcg.audit_firewall("shinyobjectz\\/raea @raea/sdk")["blocked"])
    self.assertIn("skill_inj", rcg.audit_firewall(r"~\.claude\skills\raea")["blocked"])
    self.assertIn("skill_inj", rcg.audit_firewall("/root/.claude/skills/raea ${HOME}/.claude/skills/raea ~bob/.claude/skills/raea")["blocked"])
    self.assertIn("fsl", rcg.audit_firewall(bytearray(b"shinyobjectz\\\\raea"))["blocked"])
    self.assertIn("fsl", rcg.audit_firewall(memoryview(b"shinyobjectz/raea"))["blocked"])
    cyc = {}; cyc["self"] = cyc; cyc["x"] = "SA-1.0"
    self.assertIn("weights", rcg.audit_firewall(cyc)["blocked"])
    self.assertIn("weights", rcg.audit_firewall("SA-1.0 smart-turn-v3")["blocked"])
  def test_render_goal_and_edge_cases(self):
    g = {"profile": "short_9x16"}
    self.assertTrue(rcg.check_render_goal(g, "done")["ok"])
    self.assertTrue(rcg.check_render_goal({**g, "center": [540, 960]}, "edit")["ok"])
    self.assertFalse(rcg.check_render_goal({**g, "companion_x2": 780}, "edit")["ok"])
    self.assertFalse(rcg.check_render_goal({**g, "lufs": -12.8}, "done")["ok"])
    self.assertEqual(rcg.check_render_goal(g, "ship")["issues"], ["bad_stage"])
    self.assertEqual(rcg.check_render_goal({"profile": ["short_9x16"]}, "done")["issues"], ["bad_profile"])
    self.assertFalse(rcg.check_render_goal(None, "done")["ok"])
    for bad in ({"safe_x": (900, 100)}, {"safe_x": (math.nan, 900)}, {"companion_x2": True}, {"companion_x2": 10**400}, {"lufs": math.nan}, {"true_peak_dbtp": math.inf}, {"contrast": None}, {"frozen_run_frames": -1}, {"profile": "launch_16x9", "center": (0, 0)}, {"profile": "canvas", "companion_x2": 1281}):
      self.assertFalse(rcg.check_render_goal({**g, **bad}, "done")["ok"], bad)
    self.assertFalse(rcg.check_render_goal({"profile": "training_16x9", "contrast": 7.0}, "done")["ok"])
  def test_cues_and_fingerprint(self):
    self.assertEqual(rcg.decompile_single_clock_cues({"cues": ["a", "b"]})[1]["frame"], 60)
    self.assertEqual(rcg.decompile_single_clock_cues({"cues": ["1", "2", "3", "4"]}, bpm=128.0, fps=30)[-1]["end"], 225)
    for kw in ({"bpm": 0}, {"bpm": -120}, {"bpm": 10**400}, {"bpm": 1e-10, "fps": 1e308}, {"bpm": 12000, "fps": 30}, {"fps": math.inf}, {"cues": "ab"}):
      with self.assertRaises(ValueError):
        rcg.decompile_single_clock_cues(kw if "cues" in kw else {"cues": ["a"]}, **({} if "cues" in kw else kw))
    self.assertFalse(rcg.score_taste_fingerprint({"brand": "chaos", "accent": "#005596"}, {})["ok"])
    self.assertFalse(rcg.score_taste_fingerprint({"brand": "chaoss", "accent": "#005596"}, {})["ok"])
    self.assertFalse(rcg.score_taste_fingerprint({}, {})["ok"])
    self.assertEqual(rcg.score_taste_fingerprint({"brand": "omg", "tone": True, "density": 1}, {"tone": 1, "density": 1})["score"], 0.667)
    self.assertFalse(rcg.score_taste_fingerprint({"brand": "omg", "traits": {"neon": False}}, {"avoid": ["neon"]})["ok"])
    self.assertFalse(rcg.score_taste_fingerprint({"brand": "omg", "traits": [{"k": "v"}]}, {"avoid": [{"k": "v"}]})["ok"])
    self.assertTrue(rcg.score_taste_fingerprint({"brand": "omg", "tone": 1, "density": 1}, {"tone": 1, "density": 1})["ok"])
    self.assertFalse(rcg.score_taste_fingerprint({"brand": "omg", "tone": 1, "density": 1, "traits": ["neon"]}, {"tone": 1, "density": 1, "avoid": ["neon", "neon"]})["ok"])
