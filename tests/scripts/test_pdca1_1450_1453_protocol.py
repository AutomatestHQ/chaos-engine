"""CLI E2E and contract tests for #1453, #1450, and 10-host Orchestrator Parallel Protocol."""
from __future__ import annotations
from tests.support import ROOT, _TD, _wt, hooks_root, load_path_mod, references_root, skills_root
import json, os, re, subprocess, sys, unittest
from pathlib import Path
TOOL = str(ROOT / "harness" / "tool.py")
GUARD = str(hooks_root(ROOT) / "guard.py")
DG = load_path_mod(hooks_root(ROOT) / "delegation_gate.py", "ce_dg_1450")
NO_PRIV = re.compile(r"(?:ga401qm|zephyrus|/home/mohab|/users/mohab|c:\\users\\mohab|\bmohab\b|llama-coder|omg-fan|13ec0e21)", re.I)
class TestPdca1CeCore(unittest.TestCase):
 def _t(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
  return subprocess.run([sys.executable, TOOL, *args], cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=30, check=False)
 def _tj(self, *args: str, env: dict[str, str] | None = None) -> dict:
  r = self._t(*args, env=env)
  self.assertEqual(0, r.returncode, r.stdout + r.stderr)
  return json.loads(r.stdout)
 def _g(self, proj: Path, env: dict[str, str], ev: str, sid: str, prompt: str) -> subprocess.CompletedProcess[str]:
  return subprocess.run([sys.executable, GUARD], cwd=str(proj), env=env, input=json.dumps({"hook_event_name": ev, "session_id": sid, "cwd": str(proj), "prompt": prompt}), capture_output=True, text=True, timeout=30, check=False)
 def _benv(self, td: str) -> dict[str, str]:
  e = {**os.environ, "TMPDIR": td, "TEMP": td, "TMP": td, "CHAOS_ENGINE_STATE_DIR": str(Path(td) / "st"), "CHAOS_ENGINE_USER_HOME": str(Path(td) / "hm"), "CHAOS_ENGINE_STORE_REFRESH": "0"}
  e.pop("CHAOS_ENGINE_EXECUTION_MODE", None)
  return e
 def test_1453_vault_brief_native_dirs_and_lint_e2e(self) -> None:
  # assert-justified: _tj asserts returncode == 0 on every CLI invocation
  with _TD() as td:
   p = Path(td) / "v"; p.mkdir()
   notes = [("domain", "Alpha Domain", "ZXQORACLEONLY domain."), ("entities", "Beta Entity", "ZXQVMODELONLY entity."), ("concepts", "Gamma Concept", "ZXQCONCEPTONLY concept."), ("decisions", "Delta Decision", "ZXQDECISIONONLY decision."), ("technical", "Epsilon Tech", "ZXQTECHONLY tech."), ("product", "Zeta Product", "ZXQPRODONLY prod."), ("business", "Gamma Pillar", "ZXQDURONLY bus.")]
   for k, t, b in notes:
    self._tj("vault", "file-back", "--project", str(p), "--kind", k, "--title", t, "--body", b)
   self.assertEqual(len(notes), self._tj("vault", "status", "--project", str(p))["wiki_pages"])
   self.assertEqual([], self._tj("vault", "lint", "--project", str(p))["findings"])
   for cmd in ("vault", "kb"):
    self.assertIn("domain/alpha-domain.md", self._tj(cmd, "brief", "ZXQORACLEONLY", "--project", str(p))["domain_knowledge"])
   for tok, bkt, exp in (("ZXQVMODELONLY", "domain_knowledge", "entities/beta-entity.md"), ("ZXQCONCEPTONLY", "domain_knowledge", "concepts/gamma-concept.md"), ("ZXQDECISIONONLY", "domain_knowledge", "decisions/delta-decision.md"), ("ZXQTECHONLY", "technology_knowledge", "technical/epsilon-tech.md"), ("ZXQPRODONLY", "product_knowledge", "product/zeta-product.md"), ("ZXQDURONLY", "business_knowledge", "business/gamma-pillar.md")):
    self.assertIn(exp, self._tj("vault", "brief", tok, "--project", str(p))[bkt], tok)
 def test_1453_ranking_dedup_and_non_git_home_safety(self) -> None:
  # assert-justified: _tj asserts returncode == 0 on every CLI invocation
  with _TD() as td:
   p = Path(td) / "vh"; (p / "u").mkdir(parents=True)
   _wt(p / "u" / "n.py", "@app.get('/skip')\ndef f():\n return 1\n")
   env = {**os.environ, "HOME": str(p), "USERPROFILE": str(p)}
   env.pop("CHAOS_ENGINE_USER_HOME", None)
   for k, t, b in (("domain", "Shared ZXQSHARED Domain", "ZXQSHARED in domain."), ("decisions", "Shared Decision", "ZXQSHARED in decisions."), ("product", "Shared Product", "ZXQSHARED in product.")):
    self._tj("vault", "file-back", "--project", str(p), "--kind", k, "--title", t, "--body", b, env=env)
   b = self._tj("kb", "brief", "ZXQSHARED", "--project", str(p), env=env)
   self.assertEqual(["domain/shared-zxqshared-domain.md", "decisions/shared-decision.md"], b["domain_knowledge"])
   self.assertEqual(["product/shared-product.md"], b["product_knowledge"])
   self.assertEqual([], b["code_entrypoints"])
 def test_1453_equal_score_tiebreak_2char_and_user_home_env(self) -> None:
  # assert-justified: _tj asserts returncode == 0 on every CLI invocation
  with _TD() as td:
   p = Path(td) / "hi"; (p / "s").mkdir(parents=True)
   _wt(p / "s" / "x.py", "@app.get('/skip')\ndef f():\n return 1\n")
   env = {**os.environ, "CHAOS_ENGINE_USER_HOME": str(p)}
   for k, t, b in (("entities", "E1", "ZXQTIE."), ("concepts", "C1", "ZXQTIE."), ("decisions", "D1", "ZXQTIE."), ("domain", "A1", "ZXQTIE."), ("technical", "T1", "AI tech."), ("technology", "T2", "AI tech.")):
    self._tj("vault", "file-back", "--project", str(p), "--kind", k, "--title", t, "--body", b, env=env)
   bt = self._tj("vault", "brief", "ZXQTIE", "--project", str(p), env=env)
   self.assertEqual(["domain/a1.md", "decisions/d1.md", "concepts/c1.md", "entities/e1.md"], bt["domain_knowledge"])
   self.assertEqual([], bt["code_entrypoints"])
   b_ai = self._tj("kb", "brief", "AI", "--project", str(p), env=env)
   self.assertEqual(["technology/t2.md", "technical/t1.md"], b_ai["technology_knowledge"])
   self.assertEqual([], b_ai["domain_knowledge"])
 def test_1450_privacy_hygiene_and_orchestrator_brief_contract(self) -> None:
  for p in (references_root(ROOT) / "profiles" / "orchestrator.md", references_root(ROOT) / "parallel-streams.md", skills_root(ROOT) / "local-runtimes" / "references" / "local-coding-delegate.md", ROOT / "harness" / "runtime" / "spawn_gate.py"):
   self.assertIsNone(NO_PRIV.search(p.read_text(encoding="utf-8")), str(p))
  orch = (references_root(ROOT) / "profiles" / "orchestrator.md").read_text(encoding="utf-8")
  for tok in ("Local Coding Environments Alignment", "installed", "running", "boot-enabled", "GPU/RAM footprint", "use | leave | disable | ask_each_time", "one_off", "standing", "single stop/start budget per session", "post-change health check", "rollback_path", "local_coding_env_policy"):
   self.assertIn(tok, orch)
  brief = (references_root(ROOT) / "parallel-streams.md").read_text(encoding="utf-8")
  for tok in ("local_coding_env_policy:", "decision:", "scope:", "allowed_mutations:", "rollback_path:", "headroom_gate:"):
   self.assertIn(tok, brief)
 def test_1450_spawn_gate_discover_envs_cli_e2e(self) -> None:
  # assert-justified: _tj asserts returncode == 0 on every CLI invocation
  with _TD() as td:
   b = Path(td); fix = b / "e.json"; pol = b / "p.json"
   _wt(fix, json.dumps([{"name": "ollama", "installed": True, "running": True, "boot_enabled": True, "ram_mb": 2048, "vram_mb": 4096, "rollback_hint": "systemctl start ollama.service"}]))
   p1 = self._t("spawn-gate", "--discover-envs", "--envs-fixture", str(fix))
   self.assertEqual(0, p1.returncode, p1.stderr); self.assertIsNone(NO_PRIV.search(p1.stdout))
   d1 = json.loads(p1.stdout); self.assertTrue(d1["alignment_required"])
   self.assertIn("use|leave|disable|ask_each_time", d1["alignment_prompt"]); self.assertIn("one_off|standing", d1["alignment_prompt"])
   self.assertEqual("ask_each_time", d1["local_coding_env_policy"]["decision"])
   self.assertEqual("none", d1["local_coding_env_policy"]["allowed_mutations"])
   self.assertEqual(1, d1["safety_gates"]["single_stop_start_budget_per_session"])
   self.assertTrue(d1["safety_gates"]["post_change_health_check_required"])
   _wt(pol, json.dumps({"decision": "use", "scope": "standing", "allowed_mutations": "start_stop_once", "rollback_path": "systemctl stop ollama.service"}))
   d2 = self._tj("spawn-gate", "--discover-envs", "--envs-fixture", str(fix), "--policy-file", str(pol))
   self.assertFalse(d2["alignment_required"]); self.assertEqual("", d2["alignment_prompt"])
   self.assertEqual("use", d2["local_coding_env_policy"]["decision"])
   self.assertEqual("standing", d2["local_coding_env_policy"]["scope"])
   self.assertEqual("start_stop_once", d2["local_coding_env_policy"]["allowed_mutations"])
   self.assertEqual("systemctl stop ollama.service", d2["local_coding_env_policy"]["rollback_path"])
   self.assertEqual(2, self._t("spawn-gate", "--discover-envs", "--envs-fixture", str(b / "missing.json")).returncode)
 def test_1450_spawn_gate_validation_and_policy_invariants(self) -> None:
  # assert-justified: _tj asserts returncode == 0 on every CLI invocation
  with _TD() as td:
   b = Path(td); g = b / "g.json"
   _wt(g, json.dumps([{"name": "ollama", "installed": True, "running": True, "boot_enabled": False, "ram_mb": 1024, "vram_mb": 2048}]))
   for i, raw in enumerate(("42", '{"name":"ollama"}', '[{"name":"ollama","ram_mb":NaN}]', '[{"name":"ollama","ram_mb":-5}]')):
    fp = b / f"bf{i}.json"; _wt(fp, raw)
    self.assertEqual(2, self._t("spawn-gate", "--discover-envs", "--envs-fixture", str(fp)).returncode, raw)
   for i, raw in enumerate(("[]", '{"decision":"disabl","scope":"standing"}', '{"decision":"leave","scope":"standing","allowed_mutations":"start_stop_once"}')):
    pp = b / f"bp{i}.json"; _wt(pp, raw)
    self.assertEqual(2, self._t("spawn-gate", "--discover-envs", "--envs-fixture", str(g), "--policy-file", str(pp)).returncode, raw)
   pa, pu = b / "a.json", b / "u.json"
   _wt(pa, json.dumps({"decision": "ask_each_time", "scope": "standing"}))
   da = self._tj("spawn-gate", "--discover-envs", "--envs-fixture", str(g), "--policy-file", str(pa))
   self.assertTrue(da["alignment_required"]); self.assertEqual("standing", da["local_coding_env_policy"]["scope"]); self.assertEqual("none", da["local_coding_env_policy"]["allowed_mutations"])
   _wt(pu, json.dumps({"decision": "use", "scope": "one_off"}))
   du = self._tj("spawn-gate", "--discover-envs", "--envs-fixture", str(g), "--policy-file", str(pu))
   self.assertFalse(du["alignment_required"]); self.assertEqual("use_running_only", du["local_coding_env_policy"]["allowed_mutations"])
 def test_ten_host_hook_hosts_orchestrator_parallel_e2e(self) -> None:
  with _TD() as td:
   p = Path(td) / "p"; (p / ".git").mkdir(parents=True); (p / ".chaos-engine").mkdir(); be = self._benv(td)
   for host, ev in (("claude", "UserPromptSubmit"), ("codex", "UserPromptSubmit"), ("grok", "UserPromptSubmit"), ("gemini", "BeforeAgent"), ("copilot", "userPromptSubmitted"), ("opencode", "UserPromptSubmit"), ("cursor", "beforeSubmitPrompt"), ("antigravity", "PreInvocation")):
    env = {**be, "CHAOS_ENGINE_HOST": host}
    rp = self._g(p, env, ev, f"s-{host}-p", "run orchestrator parallel for 5x PDCA")
    self.assertEqual(0, rp.returncode, rp.stderr); self.assertIn("orchestrator-mode:", rp.stdout); self.assertIn("Owner-Proxy PO", rp.stdout); self.assertEqual("orchestrated", DG.execution_mode(p, session_id=f"s-{host}-p"))
    rn = self._g(p, env, ev, f"s-{host}-n", "do not run orchestrator parallel")
    self.assertEqual(0, rn.returncode, rn.stderr); self.assertNotIn("orchestrator-mode:", rn.stdout); self.assertEqual("single", DG.execution_mode(p, session_id=f"s-{host}-n"))
 def test_playbook_and_skill_budget_contract(self) -> None:
  pb = (references_root(ROOT) / "work-github-playbook.md").read_text(encoding="utf-8")
  for tok in ("single` strictly remains the default", "rehydrate ChaosBrain business/product/feature-list wiki notes", ">= 5", "2->3->4->max safe", "Pre-Authorized Owner-Proxy PO", "Caliber v2.1", "ok: True", "Configurable `X`-Cycle PDCA", "CalVer APK build", "live daemon-to-mobile linkage E2E"):
   self.assertIn(tok, pb)
  self.assertLessEqual((skills_root(ROOT) / "chaos-engine" / "SKILL.md").stat().st_size, 2544)
 def test_ten_host_bot_hosts_entry_e2e(self) -> None:
  with _TD() as td:
   p = Path(td) / "p"; (p / ".git").mkdir(parents=True); (p / ".chaos-engine").mkdir(); be = self._benv(td)
   for bot in ("grok-bot", "openbot"):
    env = {**be, "CHAOS_ENGINE_HOST": bot}
    rd = self._t("entry", "--full", "--project", str(p), env=env); self.assertEqual(0, rd.returncode, rd.stderr); self.assertNotIn("orchestrator-mode:", rd.stdout)
    ro = self._t("entry", "--full", "--orchestrated", "--project", str(p), env=env); self.assertEqual(0, ro.returncode, ro.stderr)
    self.assertIn("orchestrator-mode:", ro.stdout); self.assertIn("default=single", ro.stdout); self.assertIn("APK/daemon/sideload linkage E2E", ro.stdout)
   bp = self._t("entry", "--bot-paste", env={**be, "CHAOS_ENGINE_HOST": "grok-bot"})
   self.assertEqual(0, bp.returncode, bp.stderr); self.assertIn("Default mode: single", bp.stdout); self.assertIn("--orchestrated", bp.stdout)
   self.assertEqual(2, self._t("entry", "--direct", "--orchestrated", "--project", str(p), env={**be, "CHAOS_ENGINE_HOST": "openbot"}).returncode)
 def test_orchestrator_negations_url_paths_and_persisted_mode_e2e(self) -> None:
  with _TD() as td:
   p = Path(td) / "p"; (p / ".git").mkdir(parents=True); (p / ".chaos-engine").mkdir(); env = {**self._benv(td), "CHAOS_ENGINE_HOST": "claude"}
   for i, pr in enumerate(("read docs/orchestrator-parallel.md", "see https://example.com/orchestrator-parallel", "do not run in orchestrator mode", "do not want to run in orchestrator mode", "don't want to use subagents", "stop using orchestrator mode", "avoid using orchestrator mode", "without enabling orchestrator mode", "turn off orchestrator mode", "avoid the orchestrator mode", "orchestrator mode: off", "orchestrator mode is disabled", "orchestrator mode is not enabled")):
    sid = f"sn-{i}"; r = self._g(p, env, "UserPromptSubmit", sid, pr)
    self.assertEqual(0, r.returncode, r.stderr); self.assertNotIn("orchestrator-mode:", r.stdout, pr); self.assertEqual("single", DG.execution_mode(p, session_id=sid), pr)
if __name__ == "__main__":
 unittest.main()
