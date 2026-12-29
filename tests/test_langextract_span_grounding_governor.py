# SPDX-License-Identifier: MIT
import importlib.util as u, math, pathlib as p, unittest
_s = u.spec_from_file_location("g", p.Path(__file__).resolve().parents[1] / "addons/design-skills/scripts/langextract_span_grounding_governor.py")
g = u.module_from_spec(_s); _s.loader.exec_module(g)

class T(unittest.TestCase):
  def test_dp_lcs_arabic_and_quarantine(self):
    r = g.align_spans_dp_lcs(
      "R. أعلن أحمد عن محرك الاختبار R.",
      [{"class": "a", "text": "R"}, {"class": "c", "text": "اعلن احمد محرك الاختبارات"}, {"class": "a", "text": "R"}, {"class": "e", "text": " \u200f"}, {"class": "e", "text": None}, {"class": "h", "text": "X"}, {"class": "h", "text": "X"}],
    )
    self.assertEqual([x["status"] for x in r["grounded"]], ["match_exact", "match_fuzzy", "match_exact"])
    self.assertLess(r["grounded"][0]["char_interval"][0], r["grounded"][2]["char_interval"][0])
    self.assertEqual(len(r["quarantined"]), 1)
    for kw in ({"threshold": math.nan}, {"threshold": 0.0}, {"min_density": 1.5}, {"max_ops": 0}, {"max_ops": True}):
      with self.assertRaises(ValueError):
        g.align_spans_dp_lcs("A", [], **kw)
  def test_fewshot_prefix_and_voting(self):
    self.assertTrue(g.validate_fewshot_alignment([{"text": "A", "extractions": [{"class": "k", "text": "A"}]}])["ok"])
    self.assertFalse(g.validate_fewshot_alignment([{"text": "A", "extractions": [{"class": "k", "text": "Z"}]}])["ok"])
    self.assertFalse(g.validate_fewshot_alignment([None])["ok"])
    self.assertEqual(g.build_prefix_cached_prompt("R", [1], "{}", "1")["static_prefix"], g.build_prefix_cached_prompt("R", [1], "{}", "2")["static_prefix"])
    self.assertEqual(g.build_prefix_cached_prompt("R", [], "{}", "x", None)["dynamic_suffix"], "\nx")
    with self.assertRaises(ValueError):
      g.vote_multipass_spans([])
    v = g.vote_multipass_spans([
      [{"class": "a", "text": "R", "char_interval": None, "status": "match_exact"}, {"class": "a", "text": "R", "char_interval": (0, 1), "status": "match_fuzzy"}],
      [{"class": "a", "text": "R", "char_interval": (0, 1), "status": "match_exact"}],
    ])
    self.assertEqual((v[0]["status"], v[0]["consensus"]), ("match_exact", 1.0))
