"""10-host orchestrator mode trigger parity, keywords sync, and heredoc prose guard E2E (#1490)."""
from __future__ import annotations
import json, os, subprocess, sys, unittest
from pathlib import Path
from tests.support import ROOT, hooks_root, load_path_mod, references_root, _TD

LC = load_path_mod(hooks_root(ROOT) / "lifecycle.py", "ce_lc_1490")
DG = load_path_mod(hooks_root(ROOT) / "delegation_gate.py", "ce_dg_1490")
AR = load_path_mod(hooks_root(ROOT) / "guard_policies" / "admin_receipt.py", "ce_ar_1490")
HOOK_HOSTS = ("claude", "codex", "grok", "copilot", "opencode", "antigravity", "cursor", "gemini")


class TestOrchestratorParity1490(unittest.TestCase):
 def test_aliases_negations_and_keywords_sync(self) -> None:
  for hit in ("act as orchestrator", "ask as orchestrator", "Ask as an orchestrator", "work as orchestrator", "orchestrator in parallel", "orchestrator parallel", "parallel implementation mode", "orchestrator mode"):
   out = LC.orchestrator_mode_directive(hit)
   self.assertIn("orchestrator-mode:", out, hit)
   self.assertIn("default=single", out, hit)
   self.assertIn("PDCA-1", out, hit)
  for miss in ("", "fix bug", "single mode", "do not ask as orchestrator", "don't work as orchestrator", "never ask to act as orchestrator", "do not act as orchestrator", "orchestrator mode: off", "work as orchestrator is disabled"):
   self.assertEqual(LC.orchestrator_mode_directive(miss), "", miss)
  kw = {r["id"]: r for r in json.loads((references_root(ROOT) / "keywords.json").read_text(encoding="utf-8"))["keywords"]}
  lines = (hooks_root(ROOT) / "lifecycle.py").read_text(encoding="utf-8").splitlines()
  for kid in ("orchestrator-mode", "work-as-orchestrator"):
   self.assertEqual(kw[kid]["enforced_by"], "code", kid)
   ln = int(kw[kid]["code_refs"][0].split(":")[1])
   self.assertIn("def orchestrator_mode_directive", lines[ln - 1], kid)
  self.assertTrue({"act as orchestrator", "ask as orchestrator", "work as orchestrator"} <= set(kw["orchestrator-mode"]["phrases"]))

 def test_10_host_live_dispatch_and_bot_entry_cli(self) -> None:
  with _TD() as td:
   proj = Path(td) / "proj"; (proj / ".git").mkdir(parents=True); (proj / ".chaos-engine").mkdir()
   base_env = {**os.environ, "TMPDIR": td, "TEMP": td, "XDG_STATE_HOME": str(Path(td) / "xdg")}
   for idx, host in enumerate(HOOK_HOSTS):
    ev_name = "PreInvocation" if host == "antigravity" else "UserPromptSubmit"
    prompt = ("ask as orchestrator", "work as orchestrator", "act as orchestrator")[idx % 3]
    sid = f"s-1490-{host}"
    p = subprocess.run([sys.executable, str(hooks_root(ROOT) / "guard.py")], input=json.dumps({"hook_event_name": ev_name, "session_id": sid, "cwd": str(proj), "prompt": prompt}), capture_output=True, text=True, cwd=proj, env={**base_env, "CHAOS_ENGINE_HOST": host}, check=False)
    self.assertEqual(p.returncode, 0, f"{host}: {p.stderr}")
    self.assertIn("orchestrator-mode:", p.stdout, host)
    self.assertEqual(DG.execution_mode(proj, session_id=sid), "orchestrated", host)
    sid_neg = f"s-1490-neg-{host}"
    p2 = subprocess.run([sys.executable, str(hooks_root(ROOT) / "guard.py")], input=json.dumps({"hook_event_name": ev_name, "session_id": sid_neg, "cwd": str(proj), "prompt": "do not ask as orchestrator"}), capture_output=True, text=True, cwd=proj, env={**base_env, "CHAOS_ENGINE_HOST": host}, check=False)
    self.assertEqual(p2.returncode, 0, f"{host}: {p2.stderr}")
    self.assertNotIn("orchestrator-mode:", p2.stdout, host)
    self.assertEqual(DG.execution_mode(proj, session_id=sid_neg), "single", host)
    sid_plain = f"s-1490-plain-{host}"
    p3 = subprocess.run([sys.executable, str(hooks_root(ROOT) / "guard.py")], input=json.dumps({"hook_event_name": ev_name, "session_id": sid_plain, "cwd": str(proj), "prompt": "fix unit test"}), capture_output=True, text=True, cwd=proj, env={**base_env, "CHAOS_ENGINE_HOST": host}, check=False)
    self.assertEqual(p3.returncode, 0, f"{host}: {p3.stderr}")
    self.assertNotIn("orchestrator-mode:", p3.stdout, host)
    self.assertEqual(DG.execution_mode(proj, session_id=sid_plain), "single", host)
   # Grok Bot & OpenBot CLI entrypoint parity + message/input event fallback
   for key in ("message", "input"):
    sid_k = f"s-1490-{key}"
    pk = subprocess.run([sys.executable, str(hooks_root(ROOT) / "guard.py")], input=json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": sid_k, "cwd": str(proj), key: "ask as orchestrator"}), capture_output=True, text=True, cwd=proj, env={**base_env, "CHAOS_ENGINE_HOST": "claude"}, check=False)
    self.assertEqual(pk.returncode, 0, pk.stderr)
    self.assertIn("orchestrator-mode:", pk.stdout, key)
   cli = subprocess.run([sys.executable, str(ROOT / "harness/tool.py"), "entry", "--full", "--orchestrated"], capture_output=True, text=True, cwd=ROOT, env=base_env, check=False)
   self.assertEqual(cli.returncode, 0, cli.stderr)
   self.assertIn("orchestrated", cli.stdout.casefold())

 def test_instruction_only_bots_and_normative_refs_single_default_parity_1583(self) -> None:
  bot_entry = (references_root(ROOT) / "bot-entry.md").read_text(encoding="utf-8")
  for needle in (
   "default=single",
   '"work github"',
   '"orchestrator mode"',
   "act/ask/work as orchestrator",
   "parallel implementation mode",
   "orchestrator in parallel",
   "tool.py entry --full --orchestrated",
   "work-github-playbook.md#orchestrator-parallel-implementation-protocol",
  ):
   self.assertIn(needle, bot_entry, needle)
  bot_router = (ROOT / "harness/runtime/ce-bot-router/SKILL.md").read_text(encoding="utf-8")
  self.assertLessEqual(len(bot_router.encode("utf-8")), 3584)
  for needle in (
   "default=single",
   "references/bot-entry.md",
   "work-github-playbook.md#orchestrator-parallel-implementation-protocol",
   "act/ask/work as orchestrator",
   "parallel implementation mode",
   "orchestrator in parallel",
   "tool.py entry --full --orchestrated",
  ):
   self.assertIn(needle, bot_router, needle)
  roles = (references_root(ROOT) / "roles.md").read_text(encoding="utf-8")
  self.assertNotIn("\nSequential orchestrated mode is the default.\n", roles)
  self.assertIn("default remains `single`", roles)
  wf01 = (references_root(ROOT) / "workflows/01-part-1.md").read_text(encoding="utf-8")
  self.assertIn("Across all 10 supported hosts, `single` is the strict overall", wf01)
  self.assertIn("When orchestrated mode is opted into", wf01)
  skill = (ROOT / "harness/skills/chaos-engine/SKILL.md").read_text(encoding="utf-8")
  self.assertIn("work-github-playbook.md#default-work-github-protocol-max-parallel-3-pdca", skill)
  self.assertIn("#orchestrator-parallel-implementation-protocol", skill)
  budget = json.loads((ROOT / "harness/manifests/always-loaded-budget.json").read_text(encoding="utf-8"))
  self.assertEqual(budget["bytes"], 7083)

 def test_heredoc_issue_create_prose_no_merge_false_positive(self) -> None:
  import time
  with _TD() as td:
   proj = Path(td) / "proj"; (proj / ".git").mkdir(parents=True); (proj / ".chaos-engine").mkdir()
   eg = load_path_mod(hooks_root(ROOT) / "entry_gate.py", "ce_eg_1490")
   eg.mark_session_injected("s-heredoc-1490", root=proj, heal_chaosbrain=False)
   eg.mark_entrypoint_acked("s-heredoc-1490", root=proj)
   cmd = "gh issue create -R AutomatestHQ/chaos-engine --title 'Fix `foo` guard' --body-file - --label enhancement <<'EOF'\nUse `gh pr merge --merge` (never `--squash` or `--auto`, don't force).\nEOF\n"
   self.assertEqual("", AR.admin_merge_block((cmd,), proj))
   p = subprocess.run([sys.executable, str(hooks_root(ROOT) / "guard.py")], input=json.dumps({"hook_event_name": "PreToolUse", "session_id": "s-heredoc-1490", "tool_name": "Bash", "cwd": str(proj), "tool_input": {"command": cmd}}), capture_output=True, text=True, cwd=proj, env={**os.environ, "CHAOS_ENGINE_HOST": "claude"}, check=False)
   self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
   self.assertNotIn("refused gh pr merge", p.stdout + p.stderr)
   # Adversarial bypasses must remain fail-closed: escaped delimiter desync, # comment cat bypass, squash, command substitution, and ReDoS.
   desync = 'gh issue create -R o/r --title x -F - <<"EO\\\\F"\nbody\nEO\\F\ngh pr merge 123 --squash\nEO\\\\F\n'
   cat_cmt = "gh issue create --title x # -b \"$(cat <<'EOF'\ngh pr merge 123 --squash\nEOF\n)\"\n"
   for bad in (desync, cat_cmt, "gh pr merge 123 --squash", "echo $(gh pr merge 123 --squash)"):
    self.assertNotEqual("", AR.admin_merge_block((bad,), proj), bad)
   t0 = time.monotonic()
   self.assertEqual(" " * 10000 + "<<x\n", AR._strip_inert_heredocs(" " * 10000 + "<<x\n"))
   self.assertLess(time.monotonic() - t0, 0.2)


if __name__ == "__main__": unittest.main()
