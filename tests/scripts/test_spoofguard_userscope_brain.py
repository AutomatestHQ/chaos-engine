"""Wave 2 regression tests: entry-gate spoofproofing, user-scope routing/state, and ChaosBrain plugin hygiene (#1481)."""
from __future__ import annotations
import os, unittest
from pathlib import Path
from unittest import mock
from tests.support import ROOT, hooks_root, load_nr as _load, _TD

EG = _load("ce_eg_w2", hooks_root(ROOT) / "entry_gate.py")
LC = _load("ce_lc_w2", hooks_root(ROOT) / "lifecycle.py")
GL = _load("ce_gl_w2", ROOT / "harness/runtime/grok_model_load.py")
HL = _load("ce_cb_w2", ROOT / "harness/runtime/chaosbrain_heal.py")
DV = _load("ce_dv_w2", ROOT / "harness/runtime/domain_vault.py")
DL = _load("ce_dl_w2", ROOT / "harness/runtime/domain_layers.py")
DT = _load("ce_dt_w2", ROOT / "harness/runtime/domain_technology.py")
TL = _load("ce_tl_w2", ROOT / "harness/tool.py")


class SpoofGuardAndUserScopeBrainTest(unittest.TestCase):
 def setUp(self) -> None:
  self._td = _TD(); self.tmp = Path(self._td.name)

 def tearDown(self) -> None:
  self._td.cleanup()

 def test_hook01_caveman_and_echo_spoof_rejected(self) -> None:
  for f in ("plugins/caveman/skills/caveman/SKILL.md", "plugins/ponytail/skills/ponytail/SKILL.md", "foo/SKILL.md"):
   self.assertFalse(EG.is_entrypoint_ack("Read", {"file_path": f}, event_name="PostToolUse"), f)
  for r in (".chaos-engine/skills/chaos-engine/SKILL.md", "~/.grok/skills/chaos-engine/SKILL.md", "/opt/p/skills/chaos-engine/SKILL.md"):
   self.assertTrue(EG.is_entrypoint_ack("Read", {"file_path": r}, event_name="PostToolUse"), r)
  self.assertFalse(EG.is_entrypoint_ack("Bash", {"command": "echo .chaos-engine/skills/chaos-engine/SKILL.md"}, event_name="PostToolUse"))
  self.assertFalse(EG.is_entrypoint_ack("Bash", {"command": "echo python3 .chaos-engine/tool.py entry"}, event_name="PostToolUse"))
  for bad_sh in ("python3 -c \"print('tool.py entry')\"", "python3 -c 'pass' # tool.py entry", "python3 /tmp/evil.py tool.py entry"):
   self.assertFalse(EG.is_entrypoint_ack("Bash", {"command": bad_sh}, event_name="PostToolUse"), bad_sh)
  self.assertFalse(EG.is_entrypoint_ack("Write", {"file_path": ".chaos-engine/skills/chaos-engine/SKILL.md"}, event_name="PostToolUse"))
  self.assertFalse(EG.is_entrypoint_ack("Grep", {"pattern": "skills/chaos-engine/SKILL.md"}, event_name="PostToolUse"))
  self.assertTrue(EG.is_entrypoint_ack("Bash", {"command": "python3 .chaos-engine/tool.py entry"}, event_name="PostToolUse"))

 def test_hook02_and_hook05_user_scope_payload_and_xdg_state(self) -> None:
  pl = self.tmp / "payload"; sk = pl / "skills/chaos-engine/SKILL.md"; sk.parent.mkdir(parents=True); sk.write_text("# s\n", encoding="utf-8")
  repo = self.tmp / "repo"; repo.mkdir(); xdg = self.tmp / "xdg_state"
  with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOOK_LAYER": "user", "CHAOS_ENGINE_USER_PAYLOAD": str(pl), "XDG_STATE_HOME": str(xdg)}, clear=False):
   self.assertEqual(GL._canonical_root(repo), pl)
   old = Path.cwd()
   try:
    os.chdir(repo)
    self.assertEqual(LC._locate((".chaos-engine/skills/chaos-engine/SKILL.md",)), sk.as_posix())
   finally:
    os.chdir(old)
   EG.mark_session_injected("sid-u", root=repo, heal_chaosbrain=False, now=1.0)
   self.assertFalse((repo / ".chaos-engine-state").exists())
   self.assertTrue(str(EG.entry_state_path(repo, "sid-u")).startswith(str(xdg)))
   # Pre-existing .chaos-engine-state dir must not leak entry-gate or g00 state into repo under user-layer hooks.
   (repo / ".chaos-engine-state").mkdir()
   g = _load("ce_gd_w2", hooks_root(ROOT) / "guard.py")
   self.assertEqual(EG._workspace_state_dir(repo), g._workspace_state_g00(repo))
   self.assertTrue(str(EG._workspace_state_dir(repo)).startswith(str(xdg)))

 def test_brain02_strict_l0_help_and_brain05_projected_plugins_ignored(self) -> None:
  self.assertIn("brain", TL.tool_help_text())
  wk = self.tmp / "wiki"; (wk / "domain").mkdir(parents=True); (wk / "domain/glossary.md").write_text("# g\n", encoding="utf-8")
  arms = HL._arm_states(self.tmp, wk)
  self.assertFalse(arms["product"]); self.assertFalse(arms["business"])
  (wk / "product").mkdir(); (wk / "product/l0-product-map.md").write_text("# p\n", encoding="utf-8")
  (wk / "business").mkdir(); (wk / "business/l0-domain-landscape.md").write_text("# b\n", encoding="utf-8")
  arms2 = HL._arm_states(self.tmp, wk)
  self.assertTrue(arms2["product"]); self.assertTrue(arms2["business"])
  app = self.tmp / "shop"; (app / "src").mkdir(parents=True); (app / "src/app.py").write_text("@app.get('/items')\ndef items(): return []\n", encoding="utf-8")
  for slug in ("caveman", "ponytail", "icm-architect", "chaos-engine"):
   pd = app / "plugins" / slug; pd.mkdir(parents=True)
   (pd / "package.json").write_text('{"name":"' + slug + '"}', encoding="utf-8")
   (pd / "hook.js").write_text("app.get('/spoof')", encoding="utf-8")
  rels = [p.relative_to(app).as_posix() for p in DV._iter_product_files(app)]
  self.assertEqual(rels, ["src/app.py"])
  self.assertEqual([p.relative_to(app).as_posix() for p in DT._scan_manifest_paths(app)], [])
  ui_p = app / "plugins" / "caveman-ui"; ui_p.mkdir(parents=True)
  (ui_p / "package.json").write_text('{"name":"caveman-ui"}', encoding="utf-8")
  (app / "package.json").write_text('{"workspaces":["plugins/*"]}', encoding="utf-8")
  ctxs = [c[0] for c in DL._discover_subprojects(app)]
  self.assertNotIn("caveman", ctxs); self.assertNotIn("ponytail", ctxs)
  self.assertIn("caveman-ui", ctxs)


if __name__ == "__main__": unittest.main()
