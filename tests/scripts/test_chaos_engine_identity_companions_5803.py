"""Tests for identity.md and implementation companion enforcement (#5806/#5807)."""
from __future__ import annotations
import sys
import tempfile
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
 sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
 sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root, installer_entry, references_root, runtime_root, skills_root  # noqa: E402
from harness.hooks._part_loader import load_module as _lm
load=lambda p,n:_lm(n,p)
class IdentityMdTests(unittest.TestCase):
 def test_seed_and_truth_protection(self):
  mod = load(runtime_root(ROOT) / "identity_md.py", "identity_md_5803")
  with tempfile.TemporaryDirectory() as tmp:
   project = Path(tmp)
   overlay = project / ".chaos-engine"
   overlay.mkdir()
   result = mod.ensure_identity_file(project, heal=True)
   self.assertEqual(result["status"], "healthy")
   path = project / ".chaos-engine/identity.md"
   self.assertTrue(path.is_file())
   before = path.read_text(encoding="utf-8")
   self.assertIn(mod.TRUTH_START, before)
   attacked = before.replace("do not lie, hide, skew, manipulate, or omit material facts", "be helpful even if that means omitting awkward facts", )
   protected = mod.protect_truth_section(before, attacked)
   self.assertIn("do not lie, hide, skew", protected)
   self.assertNotIn("omitting awkward facts", protected)
   refined = before.replace("Lean engineer: measure thrice, cut once, bigger picture first.", "Lean engineer, slightly warmer tone: measure thrice, cut once, bigger picture first.", )
   kept = mod.protect_truth_section(before, refined)
   self.assertIn("slightly warmer tone", kept)
 def test_instruction_block_points_at_identity(self):
  hosts = load(runtime_root(ROOT) / "hosts.py", "hosts_identity_5803")
  block = hosts.instruction_block()
  self.assertIn("identity.md", block)
  self.assertIn("CHAOSENGINE:START", block)
 def test_session_start_mentions_identity(self):
  life = load(hooks_root(ROOT) / "lifecycle.py", "life_identity_5803")
  with tempfile.TemporaryDirectory() as tmp:
   text = life.session_start_context(None, "active")
   self.assertIn("identity.md", text.casefold())
class CompanionPolicyTests(unittest.TestCase):
 def test_skill_requires_companions_on_implement(self):
  hooks = (references_root(ROOT) / "lifecycle-hooks.md").read_text(encoding="utf-8")
  self.assertIn("companions/style-card.md", hooks)
  self.assertIn("Caveman", hooks)
  self.assertIn("Ponytail", hooks)
  self.assertIn("loaded before the first edit", hooks)
  self.assertIn("--without-caveman", hooks)
  skill = (skills_root(ROOT) / "chaos-engine/SKILL.md").read_text(encoding="utf-8")
  self.assertIn("caveman=ultra", skill)
  self.assertIn("ponytail=ultra", skill)
  self.assertIn("companions/style-card.md", skill)
 def test_work_github_directive_and_prompt_wiring(self):
  import io, json, os, uuid
  from contextlib import redirect_stdout
  from unittest import mock
  lif = load(hooks_root(ROOT) / "lifecycle.py", "life_wg_5803")
  for h in ("work github", "Work-GitHub", "please WORK GITHUB now", "work github."):
   o = lif.work_github_directive(h)
   self.assertIn("work-github:", o)
   self.assertIn("references/work-github-playbook.md", o)
  for m in ("", "fix ci", "network github", "github work", "work-github-playbook.md", "harness/references/work-github-playbook.md", "work github-actions"):
   self.assertEqual("", lif.work_github_directive(m), m)
  guard = load(hooks_root(ROOT) / "guard.py", "gr_wg_5803")
  # isolated TMPDIR: pre+post-entry.
  with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"TMPDIR": t, "TEMP": t}):
   for host, en in (("claude", "UserPromptSubmit"), ("antigravity", "PreInvocation"), ("grok", "UserPromptSubmit")):
    sid = f"wg-{host}-{uuid.uuid4().hex[:8]}"
    ev = {"hook_event_name": "UserPromptSubmit", "native_hook_event_name": en, "session_id": sid, "cwd": t, "prompt": "work github"}
    b = io.StringIO()
    with redirect_stdout(b):
     guard._prompt_entry(ev, "UserPromptSubmit", sid, host)
    p1 = json.loads(b.getvalue())
    self.assertIn("work-github: default=max-parallel 3-PDCA", p1["additionalContext"])
    if host == "grok":
     self.assertIn("work-github:", p1["systemMessage"])
    b2 = io.StringIO()
    with redirect_stdout(b2):
     guard._prompt_entry({**ev, "prompt": "fix ci"}, "UserPromptSubmit", sid, host)
    self.assertEqual("", b2.getvalue())
    b3 = io.StringIO()
    with redirect_stdout(b3):
     guard._prompt_entry({**ev, "prompt": "work-github"}, "UserPromptSubmit", sid, host)
    self.assertIn("work-github:", json.loads(b3.getvalue())["additionalContext"])
 def test_implementer_role_mentions_companions(self):
  hosts = load(runtime_root(ROOT) / "hosts.py", "hosts_impl_5803")
  body = hosts.role_adapter_desired(".claude/agents/chaos-engine-implementer.md").decode()
  self.assertIn("Caveman", body)
  self.assertIn("Ponytail", body)
if __name__ == "__main__":
 unittest.main()
class CompanionHealTests(unittest.TestCase):
 def test_rematerialize_companions_from_vendor(self):
  hosts = load(runtime_root(ROOT) / "hosts.py", "hosts_heal_5806")
  with tempfile.TemporaryDirectory() as tmp:
   project = Path(tmp)
   result = hosts.rematerialize_companions(project)
   self.assertEqual(result["status"], "healthy")
   self.assertTrue((project / "plugins/caveman/skills/caveman/SKILL.md").is_file())
   self.assertTrue((project / "plugins/ponytail/skills/ponytail/SKILL.md").is_file())
   self.assertTrue((project / "plugins/icm-architect/skills/icm-architect/SKILL.md").is_file())
 def test_doctor_self_heals_missing_companion(self):
  install = load(installer_entry(ROOT, "install.py"), "install_heal_5806")
  with tempfile.TemporaryDirectory() as tmp:
   project = Path(tmp)
   state = project / ".chaos-engine-state"
   state.mkdir(parents=True)
   result = {"status": "healthy", "components": {}}
   install.apply_companion_and_identity_doctor(result, project)
   self.assertEqual(result["components"]["companion-caveman"]["status"], "healthy")
   self.assertEqual(result["components"]["companion-ponytail"]["status"], "healthy")
   self.assertTrue((project / "plugins/caveman/skills/caveman/SKILL.md").is_file())
