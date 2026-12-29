"""Unit & real E2E tests for PDCA-3 issues #1442 and #1433."""
from __future__ import annotations
import concurrent.futures, contextlib, json, os, re, shutil, subprocess, sys, tempfile, types, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT), str(ROOT / "harness"), str(ROOT / "scripts" / "ci")):
 if _p not in sys.path: sys.path.insert(0, _p)
from tests.support import HARNESS, load_path_mod
from tests.scripts.ce_installed_fixture import build_installed_project
import validate_agent_setup as VAS
DG = load_path_mod(HARNESS / "hooks" / "delegation_gate.py", "dg_pdca3")
RJ = load_path_mod(HARNESS / "hooks" / "retrieve_justification.py", "rj_pdca3")
HOSTS = load_path_mod(HARNESS / "runtime" / "hosts.py", "hosts_pdca3")
_HOOK_HOST_EVENTS = {
 "claude": ("UserPromptSubmit", "PreToolUse", "hookSpecificOutput", "additionalContext", 2),
 "codex": ("UserPromptSubmit", "PreToolUse", "hookSpecificOutput", "additionalContext", 2),
 "grok": ("UserPromptSubmit", "PreToolUse", "hookSpecificOutput", "additionalContext", 2),
 "gemini": ("BeforeAgent", "BeforeTool", "hookSpecificOutput", "additionalContext", 2),
 "copilot": ("userPromptSubmitted", "preToolUse", "hookSpecificOutput", "additionalContext", 2),
 "cursor": ("beforeSubmitPrompt", "preToolUse", "hookSpecificOutput", "additionalContext", 2),
 "opencode": ("prompt", "execute.before", "hookSpecificOutput", "additionalContext", 2),
 "antigravity": ("PreInvocation", "PreToolUse", None, "injectSteps", 0),
}

def _extract_prompt_ctx(host: str, raw_stdout: str) -> str:
 if not raw_stdout.strip(): return ""
 doc = json.loads(raw_stdout)
 if host == "antigravity":
  return json.dumps(doc.get("injectSteps") or doc)
 hso = doc.get("hookSpecificOutput")
 if isinstance(hso, dict) and hso.get("additionalContext"):
  return str(hso["additionalContext"])
 return str(doc.get("additionalContext") or doc.get("systemMessage") or raw_stdout)

class TestPDCA3Suite(unittest.TestCase):
 def test_1442_broad_search_context_locks_rj_and_announces_once(self) -> None:
  with tempfile.TemporaryDirectory(prefix="ce-1442-bsc-") as td:
   proj = Path(td)
   # Absent ledger must return None without creating .chaos-engine-state
   self.assertIsNone(RJ.broad_search_context(proj, "s-absent"))
   self.assertFalse((proj / ".chaos-engine-state").exists())
   RJ._mark_session(proj, "s-bsc-1442", owe=True)
   lock_calls: list[Path] = []
   orig_lock = RJ._rj_lock
   @contextlib.contextmanager
   def _spy_lock(p: Path):
    lock_calls.append(Path(p))
    with orig_lock(p):
     yield
   with mock.patch.object(RJ, "_rj_lock", side_effect=_spy_lock):
    first = RJ.broad_search_context(proj, "s-bsc-1442")
    second = RJ.broad_search_context(proj, "s-bsc-1442")
   self.assertIsNotNone(first)
   self.assertIn("retrieveOwed", first)
   self.assertIsNone(second)
   self.assertEqual([proj, proj], lock_calls)
   self.assertTrue(RJ.receipt_path(proj).with_suffix(".lock").is_file())
   # Concurrent contention: exactly one thread announces
   RJ._mark_session(proj, "s-race-1442", owe=True)
   with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    results = list(pool.map(lambda _i: RJ.broad_search_context(proj, "s-race-1442"), range(8)))
   self.assertEqual(1, sum(1 for r in results if r is not None), results)

 def test_1442_windows_rj_lock_timeout_and_retry_mocked(self) -> None:
  with tempfile.TemporaryDirectory(prefix="ce-1442-winlock-") as td:
   proj = Path(td)
   receipt_file = proj / ".chaos-engine-state" / "retrieve-justification.json"
   fake_msvcrt = types.ModuleType("msvcrt")
   fake_msvcrt.LK_NBLCK = 1
   fake_msvcrt.LK_UNLCK = 0
   calls: list[tuple[int, int, int]] = []
   def _always_busy(fd: int, mode: int, nbytes: int) -> None:
    calls.append((fd, mode, nbytes))
    raise OSError("lock held")
   fake_msvcrt.locking = _always_busy
   with mock.patch.dict(sys.modules, {"msvcrt": fake_msvcrt}), mock.patch.object(RJ, "receipt_path", return_value=receipt_file), mock.patch.object(RJ.os, "name", "nt"), mock.patch.object(RJ.time, "sleep") as slp:
    with self.assertRaisesRegex(TimeoutError, "retrieve-justification lock timeout"):
     with RJ._rj_lock(proj):
      pass
   self.assertEqual(50, len(calls))
   self.assertTrue(all(mode == fake_msvcrt.LK_NBLCK for _, mode, _ in calls))
   self.assertEqual(50, slp.call_count)
   # Succeed on 2nd attempt -> yields and unlocks cleanly in finally
   retry_calls: list[int] = []
   def _flaky(fd: int, mode: int, nbytes: int) -> None:
    del fd, nbytes
    retry_calls.append(mode)
    if len(retry_calls) == 1:
     raise OSError("transient busy")
   fake_msvcrt.locking = _flaky
   entered = False
   with mock.patch.dict(sys.modules, {"msvcrt": fake_msvcrt}), mock.patch.object(RJ, "receipt_path", return_value=receipt_file), mock.patch.object(RJ.os, "name", "nt"), mock.patch.object(RJ.time, "sleep"):
    with RJ._rj_lock(proj):
     entered = True
   self.assertTrue(entered)
   self.assertEqual([fake_msvcrt.LK_NBLCK, fake_msvcrt.LK_NBLCK, fake_msvcrt.LK_UNLCK], retry_calls)

 def test_1442_installer_rollback_test_decoupled_from_literal_indent(self) -> None:
  src = (ROOT / "tests" / "scripts" / "test_chaos_engine_installer.py").read_text(encoding="utf-8")
  self.assertNotIn('\'        "antigravity": "AGENTS.md",\\n\'', src)
  needle_re = re.compile(r'(?m)^[ \t]*"antigravity"\s*:\s*"AGENTS\.md"\s*,\r?\n')
  for sample in (
   ' "antigravity": "AGENTS.md",\n',
   '    "antigravity": "AGENTS.md",\n',
   '        "antigravity": "AGENTS.md",\n',
   '\t"antigravity": "AGENTS.md",\r\n',
  ):
   self.assertEqual("", needle_re.sub("", sample), sample)

 def test_1442_bootstrap_user_scope_allow_and_strict_denials(self) -> None:
  with tempfile.TemporaryDirectory(prefix="ce-1442-bs-") as td:
   base = Path(td)
   repo = base / "repo"
   (repo / ".git").mkdir(parents=True)
   (repo / "installer").mkdir()
   (repo / "sub").mkdir()
   (repo / "src").mkdir()
   (repo / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
   bs_body = 'from pathlib import Path\nPath("src/app.py").write_text("hi", encoding="utf-8")\n'
   shim_body = '"""Root forwarder for installer/bootstrap.py (SHIM_POLICY)."""\n' + bs_body
   (repo / "installer" / "bootstrap.py").write_text(bs_body, encoding="utf-8")
   (repo / "bootstrap.py").write_text(shim_body, encoding="utf-8")
   (repo / "scripts" / "ci").mkdir(parents=True)
   (repo / "scripts" / "ci" / "hygiene_shrink.py").write_text(bs_body, encoding="utf-8")
   outside = base / "outside"
   outside.mkdir()
   (outside / "installer").mkdir()
   (outside / "installer" / "bootstrap.py").write_text(bs_body, encoding="utf-8")
   consumer = base / "consumer"
   (consumer / ".git").mkdir(parents=True)
   (consumer / "src").mkdir()
   (consumer / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
   (consumer / "bootstrap.py").write_text(bs_body, encoding="utf-8")
   DG.set_execution_mode(consumer, "orchestrated")
   link_repo: Path | None = base / "repo-link"
   try:
    link_repo.symlink_to(repo)
   except (OSError, NotImplementedError):
    link_repo = None
   DG.set_execution_mode(repo, "orchestrated")
   for ok_cmd in (
    "python3 installer/bootstrap.py --scope user",
    "python3 installer/bootstrap.py --scope user --hosts claude,codex --yes --no-store-schedule --no-optimize -q",
    "python3 bootstrap.py --scope=user --dry-run",
    f"cd {repo} && python3 installer/bootstrap.py --scope user --yes",
    f"cd -- {repo} && python3 bootstrap.py --scope user",
   ):
    self.assertIsNone(DG._orchestrate_script_denial("Bash", {"command": ok_cmd}, (ok_cmd,), repo), ok_cmd)
   self.assertIsNone(DG._orchestrate_script_denial("Bash", {"command": f"cd {repo} && python3 installer/bootstrap.py --scope user"}, (f"cd {repo} && python3 installer/bootstrap.py --scope user",), repo / "sub"))
   bad_cmds = [
    "python3 installer/bootstrap.py --scope project",
    "python3 installer/bootstrap.py --scope both",
    "python3 installer/bootstrap.py --scope user --scope project",
    "python3 installer/bootstrap.py --scope user --hosts {claude,--scope,project}",
    "python3 installer/bootstrap.py --scope user --hosts $EVIL",
    "python3 installer/bootstrap.py --scope user --hosts claude*",
    "/tmp/evil/python3 installer/bootstrap.py --scope user",
    "python3 installer/bootstrap.py --scope user --source /tmp/evil",
    "python3 installer/bootstrap.py --scope user --repository attacker/evil",
    "python3 installer/bootstrap.py --scope user --branch pwn",
    "python3 installer/bootstrap.py --scope user --no-user-hooks",
    "python3 installer/bootstrap.py --scope user --mode replace",
    f"cd {repo} && python3 installer/bootstrap.py --scope user && echo x > src/app.py",
    f"cd {outside} && python3 installer/bootstrap.py --scope user",
    f"cd {repo} && python3 scripts/ci/hygiene_shrink.py --dry-run",
   ]
   if link_repo is not None:
    bad_cmds.append(f"cd {link_repo} && python3 installer/bootstrap.py --scope user")
   for bad_cmd in bad_cmds:
    self.assertIsNotNone(DG._orchestrate_script_denial("Bash", {"command": bad_cmd}, (bad_cmd,), repo), bad_cmd)
   # Consumer repo with non-CE root bootstrap.py must remain denied
   self.assertIsNotNone(DG._orchestrate_script_denial("Bash", {"command": "python3 bootstrap.py --scope user"}, ("python3 bootstrap.py --scope user",), consumer))
   # Windows quote-stripping & %VAR% rejection
   with mock.patch.object(DG.os, "name", "nt"):
    self.assertEqual("user", DG._strip_win_quote('"user"'))
    self.assertEqual("--scope=user", DG._strip_win_flag_token('--scope="user"'))
    self.assertEqual("--hosts=claude,codex", DG._strip_win_flag_token('--hosts="claude,codex"'))
    self.assertIsNone(DG._strip_win_quote('"unterminated'))
    self.assertTrue(DG._has_unsafe_shell_chars("py -3 installer/bootstrap.py --scope user --hosts %EVIL%"))

 def test_1433_ten_host_e2e_routing_single_default_and_essential_pillars(self) -> None:
  parity = json.loads((ROOT / "scripts" / "ci" / "agent_harness_parity.json").read_text(encoding="utf-8"))
  self.assertEqual(10, len(parity["hosts"]))
  self.assertEqual(set(_HOOK_HOST_EVENTS) | {"grok-bot", "openbot"}, set(parity["hosts"]))
  guard_py = str(HARNESS / "hooks" / "guard.py")
  tool_py = str(HARNESS / "tool.py")
  with tempfile.TemporaryDirectory(prefix="ce-1433-10host-") as td:
   base = Path(td)
   for host, (prompt_ev, pre_ev, _wrap, _field, deny_rc) in _HOOK_HOST_EVENTS.items():
    with self.subTest(host=host):
     proj = build_installed_project(base / f"ws-{host}")
     env = {
      **os.environ,
      "TMPDIR": str(base), "TEMP": str(base), "TMP": str(base),
      "CHAOS_ENGINE_HOST": host,
      "CHAOS_ENGINE_STATE_DIR": str(base / f"state-{host}"),
      "CHAOS_ENGINE_USER_HOME": str(base / f"home-{host}"),
     }
     env.pop("CHAOS_ENGINE_EXECUTION_MODE", None)
     def _invoke(payload: dict[str, object], _env=env, _proj=proj) -> subprocess.CompletedProcess[str]:
      return subprocess.run([sys.executable, guard_py], input=json.dumps(payload), capture_output=True, text=True, cwd=_proj, env=_env, timeout=30, check=False)
     # 1) Plain prompt -> single by default, no orchestrator directive
     sid_def = f"s-1433-{host}-def"
     r_def = _invoke({"hook_event_name": prompt_ev, "session_id": sid_def, "cwd": str(proj), "prompt": "fix typo in README"})
     self.assertEqual(0, r_def.returncode, r_def.stderr)
     self.assertNotIn("orchestrator-mode:", _extract_prompt_ctx(host, r_def.stdout))
     self.assertEqual("single", DG.execution_mode(proj, session_id=sid_def))
     # 2) Orchestrator trigger -> routes to orchestrator-mode with default=single
     sid_orc = f"s-1433-{host}-orc"
     r_orc = _invoke({"hook_event_name": prompt_ev, "session_id": sid_orc, "cwd": str(proj), "prompt": "act as orchestrator for this wave"})
     self.assertEqual(0, r_orc.returncode, r_orc.stderr)
     ctx = _extract_prompt_ctx(host, r_orc.stdout)
     self.assertIn("orchestrator-mode:", ctx)
     self.assertIn("default=single", ctx)
     self.assertEqual("orchestrated", DG.execution_mode(proj, session_id=sid_orc))
     # 3) Negation stays single
     sid_neg = f"s-1433-{host}-neg"
     r_neg = _invoke({"hook_event_name": prompt_ev, "session_id": sid_neg, "cwd": str(proj), "prompt": "do not act as orchestrator"})
     self.assertEqual(0, r_neg.returncode, r_neg.stderr)
     self.assertNotIn("orchestrator-mode:", _extract_prompt_ctx(host, r_neg.stdout))
     self.assertEqual("single", DG.execution_mode(proj, session_id=sid_neg))
     # 4) Essential Pillars enforcement on subagent dispatch
     r_miss = _invoke({"hook_event_name": pre_ev, "session_id": sid_def, "cwd": str(proj), "tool_name": "invoke_subagent", "tool_input": {"subagent_type": "research", "prompt": "inspect the repo read-only"}})
     self.assertEqual(deny_rc, r_miss.returncode, r_miss.stdout + r_miss.stderr)
     combined_miss = r_miss.stdout + r_miss.stderr
     self.assertIn("Essential Pillars:", combined_miss)
     self.assertIn("caveman=ultra", combined_miss)
     r_ok = _invoke({"hook_event_name": pre_ev, "session_id": sid_def, "cwd": str(proj), "tool_name": "invoke_subagent", "tool_input": {"subagent_type": "research", "prompt": DG.ESSENTIAL_PILLARS_TEMPLATE + "\ninspect the repo read-only"}})
     self.assertEqual(0, r_ok.returncode, r_ok.stdout + r_ok.stderr)
     self.assertNotIn("Essential Pillars:", r_ok.stdout + r_ok.stderr)
   # 5) Instruction-only bots: Grok Bot & OpenBot E2E
   bot_proj = build_installed_project(base / "ws-bots")
   self.assertTrue({"grok-bot", "openbot"} <= set(HOSTS.INSTRUCTION_ONLY_HOSTS))
   (bot_proj / "AGENTS.md").write_text(HOSTS.agents_md_block(project=bot_proj), encoding="utf-8")
   self.assertEqual("healthy", HOSTS.openbot_skill_contract_status(bot_proj)["status"])
   bot_env = {**os.environ, "CHAOS_ENGINE_STATE_DIR": str(base / "state-bot"), "CHAOS_ENGINE_USER_HOME": str(base / "home-bot"), "CHAOS_ENGINE_STORE_REFRESH": "0"}
   bp_paste = subprocess.run([sys.executable, tool_py, "entry", "--bot-paste"], cwd=bot_proj, env={**bot_env, "CHAOS_ENGINE_HOST": "grok-bot"}, capture_output=True, text=True, timeout=30, check=False)
   self.assertEqual(0, bp_paste.returncode, bp_paste.stderr)
   self.assertIn("ChaosEngine bot entry", bp_paste.stdout)
   self.assertIn("skills/chaos-engine/SKILL.md", bp_paste.stdout)
   for bot_host in ("grok-bot", "openbot"):
    with self.subTest(host=bot_host):
     bp = subprocess.run([sys.executable, tool_py, "entry", "--full"], cwd=bot_proj, env={**bot_env, "CHAOS_ENGINE_HOST": bot_host}, capture_output=True, text=True, timeout=30, check=False)
     self.assertEqual(0, bp.returncode, bp.stderr)
     self.assertIn("single", bp.stdout)
     self.assertIn("orchestrator mode", bp.stdout)
     self.assertIn("caveman=ultra", bp.stdout)
     self.assertIn("ponytail=ultra", bp.stdout)
     self.assertIsNotNone(DG.companion_flags_denied("research the repo"))
     self.assertIsNone(DG.companion_flags_denied(DG.ESSENTIAL_PILLARS_TEMPLATE))

 def test_1433_validate_agent_setup_zero_drift_and_budget_headroom_alerts(self) -> None:
  proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "ci" / "validate_agent_setup.py"), "--skip-external", "--json"], cwd=ROOT, capture_output=True, text=True, timeout=60, check=False)
  self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
  rep = json.loads(proc.stdout)
  self.assertTrue(rep["ok"], rep)
  self.assertEqual([], rep["warnings"], rep)
  self.assertEqual([], rep["errors"], rep)
  self.assertEqual(10, rep["hosts_expected"])
  by_surface = {row["surface"]: row for row in rep["budgets"]}
  self.assertLessEqual(by_surface["harness/skills/chaos-engine/SKILL.md"]["bytes"], VAS.SKILL_MD_MAX_BYTES)
  self.assertLessEqual(by_surface["docs/agents/reference.md"]["bytes"], VAS.AGENT_REF_MAX_BYTES)
  self.assertLessEqual(by_surface["llms.txt"]["bytes"], VAS.LLMS_MAX_BYTES)
  al_bytes = by_surface["harness/manifests/always-loaded-budget.json"]["bytes"]
  self.assertGreater(al_bytes, 0)
  self.assertLessEqual(al_bytes, VAS.ALWAYS_LOADED_MAX_BYTES)
  # Headroom alert, CRLF normalization & hard cap enforcement in clean temp dir
  with tempfile.TemporaryDirectory(prefix="ce-1433-budget-") as td:
   t = Path(td)
   for rel in (
    "harness/skills/chaos-engine/SKILL.md",
    "docs/agents/reference.md",
    "llms.txt",
    "harness/manifests/always-loaded-budget.json",
    "harness/manifests/harness-index.json",
   ):
    dst = t / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / rel, dst)
   skill_p = t / "harness" / "skills" / "chaos-engine" / "SKILL.md"
   base_bytes = skill_p.read_bytes()
   # CRLF line endings must not false-fail budget
   skill_p.write_bytes(base_bytes.replace(b"\n", b"\r\n"))
   crlf_rep = VAS.byte_budget_report(t)
   self.assertEqual([], crlf_rep["errors"], crlf_rep)
   # Warn when headroom < 16 B (2535 B <= 2544 B)
   skill_p.write_bytes(base_bytes + b" " * (2535 - len(base_bytes)))
   warn_rep = VAS.byte_budget_report(t)
   self.assertEqual([], warn_rep["errors"])
   self.assertTrue(any("headroom alert" in w and "SKILL.md" in w for w in warn_rep["warnings"]), warn_rep)
   # Fail closed when > 2544 B
   skill_p.write_bytes(base_bytes + b" " * (2545 - len(base_bytes)))
   fail_rep = VAS.byte_budget_report(t)
   self.assertTrue(any("byte-budget exceeded" in e and "SKILL.md" in e for e in fail_rep["errors"]), fail_rep)

if __name__ == "__main__":
 unittest.main()
