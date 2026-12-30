"""Real CLI E2E and contract tests for #1453, #1450, and 10-host Orchestrator Parallel Protocol."""
from __future__ import annotations
from tests.support import ROOT, _TD, _wt, hooks_root, references_root, skills_root
import json, os, re, subprocess, sys, unittest
from pathlib import Path
TOOL = str(ROOT / "harness" / "tool.py")
GUARD = str(hooks_root(ROOT) / "guard.py")
FORBIDDEN_PRIVACY = re.compile(
 r"(?:ga401qm|zephyrus|/home/mohab|/users/mohab|c:\\users\\mohab|\bmohab\b|llama-coder|omg-fan|13ec0e21)",
 re.IGNORECASE,
)
class TestPdca1CeCore(unittest.TestCase):
 def _run(self, argv: list[str], *, cwd: Path, env: dict[str, str] | None = None, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
  return subprocess.run(argv, cwd=str(cwd), env=env, input=stdin, capture_output=True, text=True, timeout=30, check=False)
 def test_1453_vault_brief_native_dirs_and_lint_e2e(self) -> None:
  with _TD() as td:
   proj = Path(td) / "vault-proj"
   proj.mkdir()
   notes = [
    ("domain", "Alpha Domain", "ZXQORACLEONLY lives only in native domain note."),
    ("entities", "Beta Entity", "ZXQVMODELONLY lives only in native entity note."),
    ("concepts", "Gamma Concept", "ZXQCONCEPTONLY lives only in native concept note."),
    ("decisions", "Delta Decision", "ZXQDECISIONONLY lives only in native decision note."),
    ("technical", "Epsilon Tech", "ZXQTECHONLY lives only in native technical note."),
    ("product", "Zeta Product", "ZXQPRODONLY lives only in product note."),
    ("business", "Gamma Pillar", "ZXQDURONLY lives only in business note."),
   ]
   for kind, title, body in notes:
    p = self._run([sys.executable, TOOL, "vault", "file-back", "--project", str(proj), "--kind", kind, "--title", title, "--body", body], cwd=ROOT)
    self.assertEqual(0, p.returncode, p.stderr)
   st = self._run([sys.executable, TOOL, "vault", "status", "--project", str(proj)], cwd=ROOT)
   self.assertEqual(0, st.returncode, st.stderr)
   self.assertEqual(len(notes), json.loads(st.stdout)["wiki_pages"])
   ln = self._run([sys.executable, TOOL, "vault", "lint", "--project", str(proj)], cwd=ROOT)
   self.assertEqual(0, ln.returncode, ln.stdout + ln.stderr)
   self.assertEqual([], json.loads(ln.stdout)["findings"])
   for cmd in ("vault", "kb"):
    r_dom = self._run([sys.executable, TOOL, cmd, "brief", "ZXQORACLEONLY", "--project", str(proj)], cwd=ROOT)
    self.assertEqual(0, r_dom.returncode, r_dom.stderr)
    self.assertIn("domain/alpha-domain.md", json.loads(r_dom.stdout)["domain_knowledge"])
   for tok, bucket, expected in (
    ("ZXQVMODELONLY", "domain_knowledge", "entities/beta-entity.md"),
    ("ZXQCONCEPTONLY", "domain_knowledge", "concepts/gamma-concept.md"),
    ("ZXQDECISIONONLY", "domain_knowledge", "decisions/delta-decision.md"),
    ("ZXQTECHONLY", "technology_knowledge", "technical/epsilon-tech.md"),
    ("ZXQPRODONLY", "product_knowledge", "product/zeta-product.md"),
    ("ZXQDURONLY", "business_knowledge", "business/gamma-pillar.md"),
   ):
    res = self._run([sys.executable, TOOL, "vault", "brief", tok, "--project", str(proj)], cwd=ROOT)
    self.assertEqual(0, res.returncode, res.stderr)
    self.assertIn(expected, json.loads(res.stdout)[bucket], tok)
 def test_1453_ranking_dedup_and_non_git_home_safety(self) -> None:
  with _TD() as td:
   proj = Path(td) / "vault-home"
   proj.mkdir()
   (proj / "unrelated").mkdir()
   _wt(proj / "unrelated" / "noise.py", "@app.get('/should-not-scan')\ndef home_noise():\n return 1\n")
   env = {**os.environ, "HOME": str(proj), "USERPROFILE": str(proj)}
   for kind, title, body in (
    ("domain", "Shared ZXQSHARED Domain", "ZXQSHARED topic appears in domain."),
    ("decisions", "Shared Decision", "ZXQSHARED topic appears in decisions."),
    ("product", "Shared Product", "ZXQSHARED topic appears in product."),
   ):
    p = self._run([sys.executable, TOOL, "vault", "file-back", "--project", str(proj), "--kind", kind, "--title", title, "--body", body], cwd=ROOT, env=env)
    self.assertEqual(0, p.returncode, p.stderr)
   r_sh = self._run([sys.executable, TOOL, "kb", "brief", "ZXQSHARED", "--project", str(proj)], cwd=ROOT, env=env)
   self.assertEqual(0, r_sh.returncode, r_sh.stderr)
   b_sh = json.loads(r_sh.stdout)
   self.assertEqual(["domain/shared-zxqshared-domain.md", "decisions/shared-decision.md"], b_sh["domain_knowledge"])
   self.assertEqual(["product/shared-product.md"], b_sh["product_knowledge"])
   self.assertEqual([], b_sh["code_entrypoints"])
 def test_1450_privacy_hygiene_and_orchestrator_brief_contract(self) -> None:
  for path in (
   references_root(ROOT) / "profiles" / "orchestrator.md",
   references_root(ROOT) / "parallel-streams.md",
   skills_root(ROOT) / "local-runtimes" / "references" / "local-coding-delegate.md",
   ROOT / "harness" / "runtime" / "spawn_gate.py",
  ):
   self.assertIsNone(FORBIDDEN_PRIVACY.search(path.read_text(encoding="utf-8")), f"privacy leak in {path}")
  orch = (references_root(ROOT) / "profiles" / "orchestrator.md").read_text(encoding="utf-8")
  for tok in ("Local Coding Environments Alignment", "installed", "running", "boot-enabled", "GPU/RAM footprint", "use | leave | disable | ask_each_time", "one_off", "standing", "single stop/start budget per session", "post-change health check", "rollback_path", "local_coding_env_policy"):
   self.assertIn(tok, orch)
  brief = (references_root(ROOT) / "parallel-streams.md").read_text(encoding="utf-8")
  for tok in ("local_coding_env_policy:", "decision:", "scope:", "allowed_mutations:", "rollback_path:", "headroom_gate:"):
   self.assertIn(tok, brief)
 def test_1450_spawn_gate_discover_envs_cli_e2e(self) -> None:
  with _TD() as td:
   base = Path(td)
   fix = base / "envs.json"
   _wt(fix, json.dumps([{"name": "ollama", "installed": True, "running": True, "boot_enabled": True, "ram_mb": 2048, "vram_mb": 4096, "rollback_hint": "systemctl start ollama.service"}]))
   p1 = self._run([sys.executable, TOOL, "spawn-gate", "--discover-envs", "--envs-fixture", str(fix)], cwd=ROOT)
   self.assertEqual(0, p1.returncode, p1.stderr)
   self.assertIsNone(FORBIDDEN_PRIVACY.search(p1.stdout))
   d1 = json.loads(p1.stdout)
   self.assertTrue(d1["alignment_required"])
   self.assertIn("use|leave|disable|ask_each_time", d1["alignment_prompt"])
   self.assertIn("one_off|standing", d1["alignment_prompt"])
   self.assertEqual("ask_each_time", d1["local_coding_env_policy"]["decision"])
   self.assertEqual("none", d1["local_coding_env_policy"]["allowed_mutations"])
   self.assertEqual(1, d1["safety_gates"]["single_stop_start_budget_per_session"])
   self.assertTrue(d1["safety_gates"]["post_change_health_check_required"])
   pol = base / "policy.json"
   _wt(pol, json.dumps({"decision": "use", "scope": "standing", "allowed_mutations": "start_stop_once", "rollback_path": "systemctl stop ollama.service"}))
   p2 = self._run([sys.executable, TOOL, "spawn-gate", "--discover-envs", "--envs-fixture", str(fix), "--policy-file", str(pol)], cwd=ROOT)
   self.assertEqual(0, p2.returncode, p2.stderr)
   d2 = json.loads(p2.stdout)
   self.assertFalse(d2["alignment_required"])
   self.assertEqual("", d2["alignment_prompt"])
   self.assertEqual("use", d2["local_coding_env_policy"]["decision"])
   self.assertEqual("standing", d2["local_coding_env_policy"]["scope"])
   self.assertEqual("start_stop_once", d2["local_coding_env_policy"]["allowed_mutations"])
   self.assertEqual("systemctl stop ollama.service", d2["local_coding_env_policy"]["rollback_path"])
   bad = self._run([sys.executable, TOOL, "spawn-gate", "--discover-envs", "--envs-fixture", str(base / "missing.json")], cwd=ROOT)
   self.assertEqual(2, bad.returncode)
 def test_ten_host_hook_hosts_orchestrator_parallel_e2e(self) -> None:
  with _TD() as td:
   proj = Path(td) / "proj"
   (proj / ".git").mkdir(parents=True)
   (proj / ".chaos-engine").mkdir()
   benv = {**os.environ, "TMPDIR": td, "TEMP": td, "TMP": td, "CHAOS_ENGINE_STATE_DIR": str(Path(td) / "st"), "CHAOS_ENGINE_USER_HOME": str(Path(td) / "hm"), "CHAOS_ENGINE_STORE_REFRESH": "0"}
   benv.pop("CHAOS_ENGINE_EXECUTION_MODE", None)
   for host, ev in (("claude", "UserPromptSubmit"), ("codex", "UserPromptSubmit"), ("grok", "UserPromptSubmit"), ("gemini", "BeforeAgent"), ("copilot", "userPromptSubmitted"), ("opencode", "UserPromptSubmit"), ("cursor", "beforeSubmitPrompt"), ("antigravity", "PreInvocation")):
    env = {**benv, "CHAOS_ENGINE_HOST": host}
    rp = self._run([sys.executable, GUARD], cwd=proj, env=env, stdin=json.dumps({"hook_event_name": ev, "session_id": f"s-{host}-p", "cwd": str(proj), "prompt": "run orchestrator parallel for 5x PDCA"}))
    self.assertEqual(0, rp.returncode, rp.stderr)
    self.assertIn("orchestrator-mode:", rp.stdout)
    self.assertIn("Owner-Proxy PO", rp.stdout)
    rn = self._run([sys.executable, GUARD], cwd=proj, env=env, stdin=json.dumps({"hook_event_name": ev, "session_id": f"s-{host}-n", "cwd": str(proj), "prompt": "do not run orchestrator parallel"}))
    self.assertEqual(0, rn.returncode, rn.stderr)
    self.assertNotIn("orchestrator-mode:", rn.stdout)
 def test_playbook_and_skill_budget_contract(self) -> None:
  pb = (references_root(ROOT) / "work-github-playbook.md").read_text(encoding="utf-8")
  for tok in ("single` strictly remains the default", "rehydrate ChaosBrain business/product/feature-list wiki notes", ">= 5", "2->3->4->max safe", "Pre-Authorized Owner-Proxy PO", "Caliber v2.1", "ok: True", "Configurable `X`-Cycle PDCA", "CalVer APK build", "live daemon-to-mobile linkage E2E"):
   self.assertIn(tok, pb)
  self.assertLessEqual((skills_root(ROOT) / "chaos-engine" / "SKILL.md").stat().st_size, 2544)
 def test_ten_host_bot_hosts_entry_e2e(self) -> None:
  with _TD() as td:
   proj = Path(td) / "proj"
   (proj / ".git").mkdir(parents=True)
   (proj / ".chaos-engine").mkdir()
   benv = {**os.environ, "TMPDIR": td, "TEMP": td, "TMP": td, "CHAOS_ENGINE_STATE_DIR": str(Path(td) / "st"), "CHAOS_ENGINE_USER_HOME": str(Path(td) / "hm"), "CHAOS_ENGINE_STORE_REFRESH": "0"}
   for bot in ("grok-bot", "openbot"):
    env = {**benv, "CHAOS_ENGINE_HOST": bot}
    rd = self._run([sys.executable, TOOL, "entry", "--full", "--project", str(proj)], cwd=ROOT, env=env)
    self.assertEqual(0, rd.returncode, rd.stderr)
    self.assertNotIn("orchestrator-mode:", rd.stdout)
    ro = self._run([sys.executable, TOOL, "entry", "--full", "--orchestrated", "--project", str(proj)], cwd=ROOT, env=env)
    self.assertEqual(0, ro.returncode, ro.stderr)
    self.assertIn("orchestrator-mode:", ro.stdout)
    self.assertIn("default=single", ro.stdout)
    self.assertIn("APK/daemon/sideload linkage E2E", ro.stdout)
   bp = self._run([sys.executable, TOOL, "entry", "--bot-paste"], cwd=ROOT, env={**benv, "CHAOS_ENGINE_HOST": "grok-bot"})
   self.assertEqual(0, bp.returncode, bp.stderr)
   self.assertIn("Default mode: single", bp.stdout)
   self.assertIn("--orchestrated", bp.stdout)
if __name__ == "__main__":
 unittest.main()
