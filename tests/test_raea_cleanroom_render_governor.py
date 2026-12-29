# SPDX-License-Identifier: MIT
import importlib.util as u, pathlib as p, unittest
_s = u.spec_from_file_location("rcg", p.Path(__file__).resolve().parents[1] / "addons/design-skills/scripts/raea_cleanroom_render_governor.py")
rcg = u.module_from_spec(_s); _s.loader.exec_module(rcg)

class T(unittest.TestCase):
  def test_all(self):
    self.assertTrue(rcg.audit_firewall({"d": ["ChaosCut"]})["ok"])
    self.assertEqual(len(rcg.audit_firewall("shinyobjectz/raea raea.io/bug ~/.claude/skills/raea stable-audio-open")["blocked"]), 4)
    g = {"profile": "short_9x16"}
    self.assertTrue(rcg.check_render_goal(g, "done")["ok"])
    self.assertFalse(rcg.check_render_goal({**g, "companion_x2": 780}, "edit")["ok"])
    self.assertFalse(rcg.check_render_goal({**g, "lufs": -12.8}, "done")["ok"])
    self.assertEqual(rcg.decompile_single_clock_cues({"cues": ["a", "b"]})[1]["frame"], 60)
    self.assertFalse(rcg.score_taste_fingerprint({"brand": "chaos", "accent": "#005596"}, {})["ok"])
    self.assertTrue(rcg.score_taste_fingerprint({"brand": "omg", "tone": 1, "density": 1}, {"tone": 1, "density": 1})["ok"])
