#!/usr/bin/env python3
"""Wave 1 plan mission-leak, dropped-UX, and scroll-key tests (#1480)."""
from __future__ import annotations
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

_RT = str(Path(__file__).resolve().parents[2] / "harness/runtime")
if _RT not in sys.path: sys.path.insert(0, _RT)
import plan_autoseed, plan_cli, plan_model, plan_pane, plan_render, plan_sticky  # noqa: E402


class TestPlanWave1(unittest.TestCase):
 def test_root_fail_closed_and_stale_terminal(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   b = Path(td)
   sh, cu, ra, rb = (b / n for n in ("sh", "cu", "ra", "rb"))
   for d in (sh, cu, ra, rb): d.mkdir()
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_TASKS_DIR": str(sh), "CODEX_THREAD_ID": ""}):
    self.assertFalse(plan_sticky.plan_matches_root(sh, "m-1", ra))
    self.assertTrue(plan_sticky.plan_matches_root(cu, "m-1", ra))
    op = plan_sticky.plan_owner_path(sh, "m-1")
    op.parent.mkdir(parents=True, exist_ok=True)
    op.write_text("{bad", encoding="utf-8")
    self.assertFalse(plan_sticky.plan_matches_root(sh, "m-1", ra))
    op.write_text(json.dumps({"projectRoot": plan_sticky.normalize_project_root(rb)}))
    self.assertFalse(plan_sticky.plan_matches_root(sh, "m-1", ra))
    plan_model.save(plan_model.fresh_plan("m-1", [plan_model.blank_step("s1", "Old", "skipped")], now=10.0))
    self.assertIsNone(plan_cli.latest_active_task(root=ra))
    plan_sticky.write_plan_owner(sh, "m-1", root=ra, explicit_root=True)
    self.assertEqual(plan_cli.latest_active_task(root=ra, include_terminal=True), "m-1")
    self.assertIsNone(plan_cli.latest_active_task(root=ra, session_id="new-s"))

 def test_dropped_grok_completed_at_and_actionable(self) -> None:
  self.assertEqual(plan_model._IN_STATUS["dropped"], "skipped")
  self.assertEqual(plan_model.HOST_STATUS["grok"], plan_model._ACP)
  with tempfile.TemporaryDirectory() as td:
   tdir, repo = Path(td) / "t", Path(td) / "r"
   tdir.mkdir(); repo.mkdir()
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_TASKS_DIR": str(tdir)}):
    sv = plan_autoseed.sync_checkpoint_plan("c5", item_id="500", status="dropped", workdir=str(repo), now=42.0)
    assert sv is not None
    st = sv["steps"][0]
    self.assertEqual((st["status"], st["title"], st["note"]), ("skipped", "Item 500", "dropped"))
    self.assertEqual(sv["completedAt"], sv["startedAt"])
  pl = plan_model.fresh_plan("ap", [plan_model.blank_step("s1", "A", "done"), plan_model.blank_step("s2", "B", "skipped")], now=100.0)
  self.assertEqual(plan_model.progress(pl), (1, 2))
  self.assertEqual(plan_model.actionable_progress(pl), (1, 1, 1))
  caps = plan_render.fixed_caps(unicode=True, width=80, tty=True, color="truecolor")
  out = plan_render.render_tui(pl, caps)
  for tok in ("1/1 done", "100%", "Skipped: 1"): self.assertIn(tok, out)
  out_nc = plan_render.render_tui(pl, plan_render.fixed_caps(unicode=True, width=80, tty=True, color="none"))
  for tok in ("1/1", "100%", "Skipped: 1"): self.assertIn(tok, out_nc)
  out0 = plan_render.render_tui(plan_model.fresh_plan("z", [plan_model.blank_step("s1", "X", "skipped")], now=1.0), caps)
  for tok in ("0/0 done", "0%", "Skipped: 1"): self.assertIn(tok, out0)

 def test_seed_supersede_word_trim_and_keys(self) -> None:
  lp = "Build a comprehensive end to end verification suite covering edge cases and error handling across modules"
  sm = plan_autoseed._summarize_prompt(lp)
  self.assertTrue(len(sm) <= 80 and lp.startswith(sm) and lp[len(sm)] == " ")
  self.assertEqual(plan_pane.step_plan_key("u", 5, True, 10), (1, 4, False, 0, "scroll"))
  self.assertEqual(plan_pane.step_plan_key("d", 5, True, 10), (1, 6, False, 0, "scroll"))
  with tempfile.TemporaryDirectory() as td:
   tdir, repo = Path(td) / "t", Path(td) / "r"
   tdir.mkdir(); repo.mkdir()
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_TASKS_DIR": str(tdir)}):
    plan_model.save(plan_model.fresh_plan("mission-510", [plan_model.blank_step("s1", "D", "done")], now=5.0))
    plan_model.bind_active_task("mission-510", session_id="sid-n", root=repo, now=6.0)
    sd = plan_autoseed.seed_prompt_plan(repo, session_id="sid-n", prompt="Add checkout tests", force=True, now=10.0)
    assert sd is not None
    self.assertNotEqual(sd["task"], "mission-510")
    self.assertTrue((tdir / "mission-510.plan.json").is_file())


if __name__ == "__main__": unittest.main()
