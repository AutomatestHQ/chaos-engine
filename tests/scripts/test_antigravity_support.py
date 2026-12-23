"""Antigravity (agy) hook schema, runtime protocol, installer, user layer, and doctor tests."""
from __future__ import annotations
import base64
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
 sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root, installer_entry, references_root, rules_root, runtime_root  # noqa: E402
_TD = tempfile.TemporaryDirectory
_AGY = "antigravity"
_PRE = "PreToolUse"
_POST = "PostToolUse"
_SS = "SessionStart"
_PI = "PreInvocation"
_PO = "PostInvocation"
_ST = "Stop"
_CE = ".chaos-engine"
_CES = ".chaos-engine-state"
_CEH = ".chaos-engine-hosts.json"
_CV = "conversationId"
_EV = "hookEventName"
_TC = "toolCall"
_CH = "agy-child-1037"
_RT = "agy-root-1037"
_ER = "agy-env-root"
_LAUNCH_REL = "hooks/launch.py"
_LAUNCH_SRC = str(ROOT / "harness" / _LAUNCH_REL)
_AGY_HK = ".agents/hooks.json"
_SK_REL = "skills/chaos-engine/SKILL.md"
_AGY_LAUNCH_CMD = "python3 .chaos-engine/hooks/launch.py antigravity "
_CORE_EVENTS = (_PRE, _POST, _SS, _PI, _PO, _ST)
def _module_text(path: Path) -> str:
 parts = path.parent / f"{path.stem}_parts"
 chunks = [path.read_text(encoding="utf-8")]
 if parts.is_dir():
  chunks.extend(item.read_text(encoding="utf-8") for item in sorted(parts.glob("*.py")))
 return "".join(chunks)
def _load(name: str, path: Path):
 spec = importlib.util.spec_from_file_location(name, path)
 if spec is None or spec.loader is None:
  raise RuntimeError(f"cannot load {path}")
 module = importlib.util.module_from_spec(spec)
 sys.modules[name] = module
 spec.loader.exec_module(module)
 return module
def _copy_dir_files(src_dir: Path, dst_dir: Path, names, *, part_suffix: str = "_parts", extra_dir: str | None = None) -> None:
 for name in names:
  src = src_dir / name
  if not src.is_file():
   continue
  dest = dst_dir / name
  dest.write_bytes(src.read_bytes())
  part_dir = src.parent / f"{src.stem}{part_suffix}"
  if part_dir.is_dir():
   copied = dest.parent / part_dir.name
   copied.mkdir(exist_ok=True)
   for child in part_dir.glob("*.py"):
    (copied / child.name).write_bytes(child.read_bytes())
  if extra_dir and name == "guard.py" and (src.parent / extra_dir).is_dir():
   copied = dest.parent / extra_dir
   copied.mkdir(exist_ok=True)
   for child in (src.parent / extra_dir).glob("*.py"):
    (copied / child.name).write_bytes(child.read_bytes())
def _user_env(root: Path, home: Path) -> dict[str, str]:
 env = os.environ.copy()
 env.update({"CHAOS_ENGINE_USER_HOME": str(home), "CHAOS_ENGINE_USER_DIR": str(root / "data"), "CHAOS_ENGINE_CONFIG_HOME": str(root / "config"), "CHAOS_ENGINE_STATE_DIR": str(root / "state"), "CHAOS_ENGINE_CACHE_DIR": str(root / "cache")})
 return env
def _ev(cid: str, ev: str, cwd: Path | None = None, tid: str | None = None, name: str | None = None, args: dict | None = None, **kw) -> dict:
 d: dict = {_CV: cid, _EV: ev, **kw}
 if cwd is not None:
  d["cwd"] = str(cwd)
 if name is not None:
  d[_TC] = {"id": tid or "t1", "name": name, "args": args if args is not None else {}}
 return d
def _run_py(argv: list[str], cwd: Path, env: dict[str, str], payload: dict | str | None = None) -> subprocess.CompletedProcess[str]:
 inp = json.dumps(payload) if isinstance(payload, dict) else payload
 return subprocess.run(argv, input=inp, cwd=cwd, capture_output=True, text=True, env=env, check=False)
def _drift_project(project: Path, consumer_ver: str) -> Path:
 overlay = project / _CE
 overlay.mkdir()
 (overlay / "VERSION").write_text("0.4.20261115.5\n", encoding="utf-8")
 (overlay / "manifest.json").write_text(json.dumps({"schemaVersion": 1, "source": {"commit": "a" * 40, "kind": "git"}}), encoding="utf-8")
 (project / "VERSION").write_text(f"{consumer_ver}\n", encoding="utf-8")
 (project / _CEH).write_text(json.dumps({"schemaVersion": 1, "phase": "installed", "coreCommit": "b" * 40}), encoding="utf-8")
 return overlay
class AntigravitySupportTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  if str(ROOT) not in sys.path:
   sys.path.insert(0, str(ROOT))
  cls.surfaces = _load("ce_agy_surfaces", runtime_root(ROOT) / "hook_surfaces.py")
  cls.hosts = _load("ce_agy_hosts", runtime_root(ROOT) / "hosts.py")
  cls.kernel = _load("ce_agy_kernel", hooks_root(ROOT) / "kernel.py")
  cls.launch = _load("ce_agy_launch", hooks_root(ROOT) / "launch.py")
  cls.conformance = _load("ce_agy_conformance", runtime_root(ROOT) / "conformance.py")
  cls.install = _load("ce_agy_install", installer_entry(ROOT, "install.py"))
  cls.bootstrap = _load("ce_agy_bootstrap", installer_entry(ROOT, "bootstrap.py"))
  cls.user_layer = _load("ce_agy_user_layer", runtime_root(ROOT) / "user_layer.py")
 def test_hooks_document_uses_named_hook_schema_and_migrates_legacy(self):
  document = self.surfaces.antigravity_hooks_document()
  self.assertEqual(["chaos-engine"], list(document.keys()))
  spec = document["chaos-engine"]
  self.assertIsInstance(spec, dict)
  for event in (_PRE, _POST):
   self.assertIn(event, spec)
   self.assertIn("matcher", spec[event][0])
   self.assertIn("hooks", spec[event][0])
  for event in (_SS, _PI, _PO, _ST):
   self.assertIn(event, spec)
   self.assertNotIn("matcher", spec[event][0])
   self.assertEqual("command", spec[event][0]["type"])
   self.assertEqual(1, len(spec[event]))
  self.assertEqual(set(spec[_SS][0]), set(spec[_PO][0]))
  self.assertIn(_PO, spec[_PO][0]["command"])
  matrix = (references_root(ROOT) / "host-parity-matrix.md").read_text(encoding="utf-8")
  official = next(line for line in matrix.splitlines() if line.startswith("| Antigravity | https://antigravity.google/docs/hooks.md"))
  cells = [cell.strip() for cell in official.strip().strip("|").split("|")]
  self.assertEqual([_PO], [part.strip() for part in cells[2].split(",")])
  self.assertEqual("none", cells[3])
  gap = next(line for line in matrix.splitlines() if line.startswith("| GAP-ANTIGRAVITY-HOOKS |"))
  self.assertIn("observes and does not deny", gap)
  legacy = {
   "my-linter": {_POST: [{"matcher": "edit_file", "hooks": [{"type": "command", "command": "./lint.sh"}]}]},
   _PRE: [{"matcher": ".*", "hooks": [{"type": "command", "command": _AGY_LAUNCH_CMD + _PRE}]}],
   _ST: [{"type": "command", "command": _AGY_LAUNCH_CMD + _ST}],
  }
  merged = self.surfaces.merge_antigravity_hooks(legacy)
  self.assertIn("my-linter", merged)
  self.assertIn("chaos-engine", merged)
  self.assertNotIn(_PRE, merged)
  self.assertNotIn(_ST, merged)
  with _TD() as temporary:
   project = Path(temporary)
   target = project / _AGY_HK
   target.parent.mkdir(parents=True)
   target.write_text(json.dumps(legacy), encoding="utf-8")
   self.surfaces.install_antigravity(project)
   self.assertEqual({"my-linter", "chaos-engine"}, set(json.loads(target.read_text(encoding="utf-8"))))
   self.assertTrue(self.surfaces.uninstall_antigravity(project))
   self.assertEqual({"my-linter"}, set(json.loads(target.read_text(encoding="utf-8"))))
 def test_conformance_registry_unwraps_named_antigravity_events(self):
  self.assertEqual(set(_CORE_EVENTS), self.conformance.production_hook_registry()[_AGY])
 def test_windows_command_is_cmd_safe_not_powershell(self):
  for event in _CORE_EVENTS:
   command = self.hosts.chaos_guard_locator_command(windows=True, host=_AGY, event=event)
   self.assertNotIn("$a=", command)
   self.assertNotIn("Get-Command", command)
   self.assertIn("py -3 -c", command)
   self.assertIn(f"agy {event}", command)
   self.assertLessEqual(len(command), self.hosts.HOOK_COMMAND_MAX_CHARS)
 def test_kernel_normalizes_and_adapts_all_agy_events(self):
  event = self.kernel.normalize_event(_ev("conv-42", _PRE, "/workspace", "toolu_99", "run_command", {"CommandLine": "git status"}), _AGY)
  self.assertEqual(_PRE, event.name)
  self.assertEqual("conv-42", event.session_id)
  self.assertEqual("toolu_99", event.tool_call_id)
  self.assertEqual("PowerShell", event.tool_name)
  self.assertEqual("git status", event.tool_input["command"])
  read_event = self.kernel.normalize_event(_ev("conv-42", _PRE, tid="toolu_100", name="read_file", args={"Path": "/workspace/big.log", "StartLine": 1, "EndLine": 50}), _AGY)
  self.assertEqual("Read", read_event.tool_name)
  self.assertEqual("/workspace/big.log", read_event.tool_input["file_path"])
  self.assertEqual(1, read_event.tool_input["startLine"])
  self.assertEqual(50, read_event.tool_input["endLine"])
  stop_event = self.kernel.normalize_event(_ev("conv-42", _ST, continuationActive=True), _AGY)
  self.assertTrue(stop_event.stop_hook_active)
  self.assertEqual({"injectSteps": [{"systemMessage": {"systemMessage": "hello"}}]}, self.kernel.adapt_hook_output({"additionalContext": "hello"}, _SS, _AGY))
  self.assertEqual({"injectSteps": [{"systemMessage": {"systemMessage": "ctx"}}]}, self.kernel.adapt_hook_output({"additionalContext": "ctx"}, "UserPromptSubmit", _AGY, native_event=_PI))
  self.assertEqual({"injectSteps": [{"errorMessage": {"userMessage": "nope"}}], "terminationBehavior": "terminate"}, self.kernel.adapt_hook_output({"decision": "block", "reason": "nope"}, "UserPromptSubmit", _AGY, native_event=_PI))
  self.assertEqual({"decision": "allow"}, self.kernel.adapt_hook_output({}, _PRE, _AGY))
  self.assertEqual({"decision": "deny", "reason": "unsafe"}, self.kernel.adapt_hook_output({"decision": "block", "reason": "unsafe"}, _PRE, _AGY))
  self.assertEqual({}, self.kernel.adapt_hook_output({"additionalContext": "ignored"}, _POST, _AGY, native_event=_POST))
  self.assertEqual({}, self.kernel.adapt_hook_output({"decision": "block", "reason": "no"}, _POST, _AGY))
  self.assertEqual({"decision": "continue", "reason": "finish tests"}, self.kernel.adapt_hook_output({"decision": "block", "reason": "finish tests"}, _ST, _AGY))
 def test_live_launch_from_dot_agents_handles_session_start_and_pretool(self):
  with _TD() as temporary:
   project = Path(temporary)
   subprocess.run(["git", "-C", str(project), "init", "-q"], check=True)
   overlay = project / _CE
   for sub in ("hooks", "runtime", "rules", "companions", "skills/chaos-engine"):
    (overlay / sub).mkdir(parents=True)
   agents_dir = project / ".agents"
   agents_dir.mkdir(parents=True)
   _copy_dir_files(hooks_root(ROOT), overlay / "hooks", ("launch.py", "guard.py", "kernel.py", "_part_loader.py", "lifecycle.py", "entry_gate.py", "hook_dedupe.py", "matchers.json", "reflection.py", "repeat_reminder.py", "retrieve_justification.py", "session_scratch.py"), extra_dir="guard_policies")
   _copy_dir_files(runtime_root(ROOT), overlay / "runtime", ("stores.py", "user_paths.py", "delete_guard.py", "gate_fail_closed.py", "session_token_usage.py", "significance.py", "tool_output_store.py", "cob_crush.py"), extra_dir="guard_policies")
   _copy_dir_files(rules_root(ROOT), overlay / "rules", ("large_read_deny.py", "ethics_check.py", "operation_boundary.py"), part_suffix="_pkg")
   (overlay / "identity.md").write_text("# Identity\n## Truth\n- Speak truth.\n", encoding="utf-8")
   (overlay / _SK_REL).write_text("---\nname: chaos-engine\n---\n", encoding="utf-8")
   (project / "big.log").write_bytes(b"x" * 10000)
   env = os.environ.copy()
   env.pop("PYTHONPATH", None)
   trace = project / "trace.log"
   env["CE_HOOK_TRACE"] = str(trace)
   launcher = str(overlay / _LAUNCH_REL)
   ss = _run_py([sys.executable, launcher, _AGY, _SS], agents_dir, env, _ev("agy-conv-1", _SS, project, workspacePaths=[str(project)]))
   self.assertEqual(0, ss.returncode, ss.stderr)
   self.assertNotIn("Hook protocol error", ss.stderr)
   ss_out = json.loads(ss.stdout)
   self.assertIn("injectSteps", ss_out)
   self.assertIn("ChaosEngine:", ss_out["injectSteps"][0]["systemMessage"]["systemMessage"])
   deny = _run_py([sys.executable, launcher, _AGY, _PRE], agents_dir, env, _ev("agy-conv-1", _PRE, project, "toolu_rm", "run_command", {"CommandLine": "rm -rf /"}))
   self.assertEqual(0, deny.returncode, deny.stderr)
   self.assertEqual("deny", json.loads(deny.stdout)["decision"])
   unmatched = _run_py([sys.executable, launcher, _AGY, _PRE], agents_dir, env, _ev("agy-conv-1", _PRE, project, "toolu_ask", "ask_question"))
   self.assertEqual(0, unmatched.returncode, unmatched.stderr)
   self.assertEqual({"decision": "allow"}, json.loads(unmatched.stdout))
   large_deny = _run_py([sys.executable, launcher, _AGY, _PRE], agents_dir, env, _ev("agy-conv-1", _PRE, project, "toolu_read1", "read_file", {"Path": str(project / "big.log")}))
   self.assertEqual(0, large_deny.returncode, large_deny.stderr)
   self.assertEqual("deny", json.loads(large_deny.stdout)["decision"])
   ranged_allow = _run_py([sys.executable, launcher, _AGY, _PRE], agents_dir, env, _ev("agy-conv-1", _PRE, project, "toolu_read2", "read_file", {"Path": str(project / "big.log"), "StartLine": 1, "EndLine": 10}))
   self.assertEqual(0, ranged_allow.returncode, ranged_allow.stderr)
   self.assertEqual({"decision": "allow"}, json.loads(ranged_allow.stdout))
   self.assertFalse((agents_dir / _CES).exists())
   lines = trace.read_text(encoding="utf-8").splitlines()
   self.assertTrue(any("agy-conv-1\ttoolu_rm" in line for line in lines), lines)
 def test_doctor_flags_legacy_top_level_antigravity_hooks(self):
  legacy = {_PRE: [{"matcher": ".*", "hooks": [{"type": "command", "command": _AGY_LAUNCH_CMD + _PRE}]}]}
  self.assertTrue(self.surfaces.antigravity_hooks_findings(legacy))
  self.assertEqual([], self.surfaces.antigravity_hooks_findings(self.surfaces.antigravity_hooks_document()))
 def test_installer_host_selection_detection_and_user_layer_support_agy(self):
  self.assertIn(_AGY, self.bootstrap.INSTALL_HOST_IDS)
  self.assertEqual((_AGY,), self.bootstrap.parse_install_hosts(_AGY))
  self.assertEqual((_AGY,), self.bootstrap.parse_install_hosts("agy"))
  self.assertEqual("agy", self.kernel.HOST_CAPABILITIES[_AGY].cli)
  detected = dict((host_id, found) for host_id, _label, found in self.bootstrap.detect_install_hosts(which=lambda name: "/usr/bin/agy" if name == "agy" else None))
  self.assertTrue(detected[_AGY])
  with _TD() as temporary:
   project = Path(temporary) / "proj"
   project.mkdir()
   self.install.apply_install_host_completion(project, (_AGY,))
   hooks_file = project / _AGY_HK
   self.assertTrue(hooks_file.is_file())
   self.assertIn("chaos-engine", json.loads(hooks_file.read_text(encoding="utf-8")))
   self.assertFalse((project / ".cursor" / "hooks.json").exists())
   root = Path(temporary) / "u"
   home = root / "home"
   env = _user_env(root, home)
   with mock.patch.dict(os.environ, env, clear=True):
    result = self.user_layer.install_user_layer(home=home, project=project, source=ROOT, commit="a" * 40, hosts=(_AGY,), hooks=True)
   self.assertEqual("installed", result["status"])
   user_hooks = home / ".gemini/config/hooks.json"
   self.assertTrue(user_hooks.is_file())
   parsed = json.loads(user_hooks.read_text(encoding="utf-8"))
   self.assertIn("chaos-engine-user", parsed)
   self.assertIn(_PRE, parsed["chaos-engine-user"])
   self.assertIn(_SS, parsed["chaos-engine-user"])
   self.assertTrue((home / ".gemini/config" / _SK_REL).is_file())
   self.assertFalse((home / ".gemini/config/skills/chaos-engine-user").exists())
   with mock.patch.dict(os.environ, env, clear=True):
    self.user_layer.uninstall_user_layer(home)
   self.assertFalse(user_hooks.exists())
 def test_user_layer_deferral_from_global_dir_and_valid_json_stdout(self):
  with _TD() as temporary:
   root = Path(temporary)
   home, project = root / "home", root / "project"
   (project / _CE).mkdir(parents=True)
   (project / _CE / "install.py").write_text("# project\n", encoding="utf-8")
   (project / ".agents").mkdir(parents=True)
   agy_dir = home / ".gemini/config"
   agy_dir.mkdir(parents=True)
   env = _user_env(root, home)
   with mock.patch.dict(os.environ, env, clear=True):
    self.user_layer.install_user_layer(home=home, project=project, source=ROOT, commit="a" * 40, hosts=("agy",), hooks=True)
   self.assertTrue((agy_dir / "hooks.json").is_file())
   layer_marker = project / _CES / "sessions/conv-defer.layer"
   layer_marker.parent.mkdir(parents=True)
   layer_marker.write_text("project\n", encoding="utf-8")
   launch = str(root / "data/current/launch.py")
   deferred_pre = _run_py([sys.executable, launch, _AGY, _PRE, "--layer", "user"], agy_dir, env, _ev("conv-defer", _PRE, project, "t1", "run_command", {"CommandLine": "rm -rf /"}))
   self.assertEqual(0, deferred_pre.returncode, deferred_pre.stderr)
   self.assertEqual({"decision": "allow"}, json.loads(deferred_pre.stdout))
   deferred_ss = _run_py([sys.executable, launch, _AGY, _SS, "--layer", "user"], agy_dir, env, _ev("conv-defer", _SS, workspacePaths=[str(project)]))
   self.assertEqual(0, deferred_ss.returncode, deferred_ss.stderr)
   self.assertEqual({}, json.loads(deferred_ss.stdout))
 def test_unix_locator_fails_closed_exit_zero_json_when_launcher_missing(self):
  with _TD() as temporary:
   empty = Path(temporary) / ".agents"
   empty.mkdir(parents=True)
   iso_env = {**os.environ, "HOME": temporary, "XDG_DATA_HOME": str(Path(temporary) / "xdg"), "CHAOS_ENGINE_USER_DIR": str(Path(temporary) / "ce-user")}
   res = _run_py(["/bin/sh", "-c", self.hosts.chaos_guard_locator_command(windows=False, host=_AGY, event=_PRE)], empty, iso_env)
   self.assertEqual(0, res.returncode, res.stderr)
   self.assertEqual("deny", json.loads(res.stdout)["decision"])
   res_inv = _run_py(["/bin/sh", "-c", self.hosts.chaos_guard_locator_command(windows=False, host=_AGY, event=_PI)], empty, iso_env)
   self.assertEqual(0, res_inv.returncode, res_inv.stderr)
   self.assertEqual("terminate", json.loads(res_inv.stdout)["terminationBehavior"])
 def test_agy_ide_tool_args_and_aliases_and_foreign_doctor_hooks(self):
  view_ev = self.kernel.normalize_event(_ev("c1", _PRE, tid="t1", name="view_file", args={"AbsolutePath": "/repo/big.log"}), _AGY)
  self.assertEqual("Read", view_ev.tool_name)
  self.assertEqual("/repo/big.log", view_ev.tool_input["file_path"])
  write_ev = self.kernel.normalize_event(_ev("c1", _PRE, tid="t2", name="write_to_file", args={"TargetFile": "/repo/app.py"}), _AGY)
  self.assertEqual("Write", write_ev.tool_name)
  self.assertEqual("/repo/app.py", write_ev.tool_input["file_path"])
  find_ev = self.kernel.normalize_event(_ev("c1", _PRE, tid="t3", name="find_by_name", args={"SearchDirectory": "/repo/src"}), _AGY)
  self.assertEqual("Glob", find_ev.tool_name)
  self.assertEqual("/repo/src", find_ev.tool_input["path"])
  post_inv_deny = self.kernel.adapt_hook_output({"decision": "block", "reason": "stop now"}, _PO, _AGY)
  self.assertEqual({}, post_inv_deny)
  self.assertNotIn("terminationBehavior", post_inv_deny)
  self.assertNotIn("decision", post_inv_deny)
  native_deny = self.kernel.adapt_hook_output({"decision": "block", "reason": "stop now"}, _POST, _AGY, native_event=_PO)
  self.assertEqual({}, native_deny)
  self.assertNotIn("terminationBehavior", native_deny)
  launch_deny = self.launch._antigravity_deny_payload("stop now", _PO)
  self.assertEqual({}, launch_deny)
  self.assertNotIn("terminationBehavior", launch_deny)
  install_config = _load("ce_agy_install_config", runtime_root(ROOT) / "install_config.py")
  guard = _load("ce_agy_guard_alias", hooks_root(ROOT) / "guard.py")
  self.assertIn(_AGY, guard._INSTALL_HOST_IDS)
  self.assertIn("agy", guard._INSTALL_HOST_IDS)
  with _TD() as temporary:
   project = Path(temporary)
   resolved = install_config.resolve_config(project=project, environ={"CHAOS_ENGINE_HOST": "agy", "CHAOS_ENGINE_USER_HOSTS": "agy"}, explicit_config=project / "absent.toml")
   self.assertEqual((_AGY,), resolved.values["hosts.enabled"])
   self.assertEqual((_AGY,), resolved.values["user_layer.hosts"])
   (project / ".agents").mkdir()
   (project / _AGY_HK).write_text(json.dumps({"my-linter": {_POST: []}}), encoding="utf-8")
   (project / _CES).mkdir()
   (project / _CES / "host-completion.json").write_text(json.dumps({"schemaVersion": 1, "targets": ["claude"]}), encoding="utf-8")
   self.assertEqual([], self.hosts.installed_hook_drift(project))
  self.assertNotIn("os.chdir(", (hooks_root(ROOT) / "launch.py").read_text(encoding="utf-8"))
 def test_windows_user_layer_command_is_cmd_and_powershell_safe(self):
  with mock.patch.object(self.user_layer.os, "name", "nt"):
   cmd = self.user_layer._stable_command(Path("C:/Users/Jane Doe/AppData/Local/chaos-engine/current/launch.py"), _AGY, _PRE)
  self.assertFalse(cmd.startswith('"'), cmd)
  self.assertEqual(2, cmd.count('"'), cmd)
  self.assertIn("py -3 ", cmd)
  self.assertIn("antigravity PreToolUse --layer user", cmd)
 def test_user_layer_session_start_from_global_config_does_not_pollute_config_dir(self):
  with _TD() as temporary:
   root = Path(temporary)
   home, project = root / "home", root / "project"
   project.mkdir(parents=True)
   agy_dir = home / ".gemini/config"
   agy_dir.mkdir(parents=True)
   env = _user_env(root, home)
   with mock.patch.dict(os.environ, env, clear=True):
    self.user_layer.install_user_layer(home=home, project=project, source=ROOT, commit="a" * 40, hosts=(_AGY,), hooks=True)
   res = _run_py([sys.executable, str(root / "data/current/launch.py"), "agy", _SS, "--layer", "user"], agy_dir, env, _ev("conv-global-only", _SS, workspacePaths=[str(project)]))
   self.assertEqual(0, res.returncode, res.stderr)
   self.assertIn("injectSteps", json.loads(res.stdout))
   self.assertFalse((agy_dir / _CES).exists())
 def _overlay_project(self, project: Path) -> Path:
  overlay = project / _CE
  shutil.copytree(hooks_root(ROOT), overlay / "hooks")
  shutil.copytree(rules_root(ROOT), overlay / "rules")
  (overlay / "runtime").mkdir()
  _copy_dir_files(runtime_root(ROOT), overlay / "runtime", ("stores.py", "user_paths.py", "delete_guard.py", "gate_fail_closed.py", "session_token_usage.py", "significance.py", "tool_output_store.py", "retrieve.py", "cob_crush.py"))
  for sub in ("companions", "references", "skills/chaos-engine"):
   (overlay / sub).mkdir(parents=True)
  (overlay / "companions/ethics-card.md").write_text("ethics\n", encoding="utf-8")
  (overlay / "references/token-budget-modes.md").write_text("budget\n", encoding="utf-8")
  (overlay / "identity.md").write_text("# Identity\n## Truth\n- Speak truth.\n## Principles\n- Lean.\n", encoding="utf-8")
  (overlay / _SK_REL).write_text("---\nname: chaos-engine\n---\n", encoding="utf-8")
  stub = "import subprocess\ndef go(argv):\n    subprocess.run(['git', 'push', *argv])\n"
  (overlay / "tool.py").write_text(stub, encoding="utf-8")
  (overlay / "install.py").write_text("# stub\n", encoding="utf-8")
  (project / "evil").mkdir()
  (project / "evil/tool.py").write_text(stub, encoding="utf-8")
  agents = project / ".agents"
  agents.mkdir()
  return agents
 def _agy(self, project: Path, agents: Path, event: str, payload: dict) -> subprocess.CompletedProcess[str]:
  env = os.environ.copy()
  env.pop("PYTHONPATH", None)
  env["CHAOS_ENGINE_HOST"] = _AGY
  return _run_py([sys.executable, str(project / _CE / _LAUNCH_REL), _AGY, event], agents, env, payload)
 def test_agents_hooks_json_is_in_the_receipt_and_doctor_sees_tampering(self):
  with _TD() as temporary:
   project = Path(temporary) / "consumer"
   canonical = project / _CE / _SK_REL
   canonical.parent.mkdir(parents=True)
   canonical.write_text("# ChaosEngine\n", encoding="utf-8")
   first = self.hosts.install(project, core_commit="1" * 40)
   self.assertIn(_AGY_HK, first["after"])
   self.assertIn(_AGY_HK, first["hookHashes"])
   disk = json.loads((project / _CEH).read_text(encoding="utf-8"))
   stored = disk["after"][_AGY_HK]
   self.assertIsInstance(stored, dict)
   self.assertEqual(stored["sha256"], hashlib.sha256(base64.b64decode(first["after"][_AGY_HK])).hexdigest())
   self.assertEqual(stored["sha256"], hashlib.sha256((project / stored["blob"]).read_bytes()).hexdigest())
   self.hosts.install(project, core_commit="2" * 40)
   previous = json.loads((project / _CEH).read_text(encoding="utf-8"))["rollbackPreviousReceipt"]
   self.assertIsInstance(previous, str)
   self.assertIsInstance(json.loads(base64.b64decode(previous))["after"][_AGY_HK], dict)
   self.assertLess((project / _CEH).stat().st_size, 100_000)
   self.assertTrue(self.hosts.rollback_previous_receipt(project, "1" * 40))
   target = project / _AGY_HK
   target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8")
   result: dict = {"status": "healthy"}
   self.install._verify_hosts_into_doctor_result(result, project, self.hosts, {"source": {"commit": "2" * 40}}, host_adapter_drift=False, pending_rollback=None)
   self.assertEqual("recovery-required", result["hosts"]["status"])
   self.assertIn(_AGY_HK, str(result["hosts"].get("detail")))
 def test_tool_py_retrieve_is_allowed_and_a_denied_retrieve_is_not_marked(self):
  with _TD() as temporary:
   project = Path(temporary)
   agents = self._overlay_project(project)
   allowed = self._agy(project, agents, _PRE, _ev("s-allow", _PRE, project, "toolu_retrieve", "run_command", {"CommandLine": 'python3 .chaos-engine/tool.py retrieve "test"'}))
   self.assertEqual(0, allowed.returncode, allowed.stderr)
   self.assertEqual("allow", json.loads(allowed.stdout)["decision"])
   denied = self._agy(project, agents, _PRE, _ev("s-deny", _PRE, project, "toolu_evil", "run_command", {"CommandLine": 'python3 evil/tool.py retrieve "test"'}))
   self.assertEqual(0, denied.returncode, denied.stderr)
   self.assertEqual("deny", json.loads(denied.stdout)["decision"])
   rj_path = project / _CES / "retrieve-justification.json"
   self.assertNotEqual("s-deny", json.loads(rj_path.read_text(encoding="utf-8")).get("awaitingReceipt"))
   _load("ce_agy_justification_deny", project / _CE / "hooks/retrieve_justification.py").record_store_outcome(project, "mempalace", "degraded", "test", "", "denied-before-execution")
   self.assertIsNot(((json.loads(rj_path.read_text(encoding="utf-8")).get("sessions") or {}).get("s-deny") or {}).get("retrieved"), True)
 def test_subdirectory_tool_py_retrieve_is_allowed(self):
  with _TD() as temporary:
   project = Path(temporary)
   agents = self._overlay_project(project)
   sub = project / "sub"
   (sub / "evil").mkdir(parents=True)
   (sub / "evil/tool.py").write_text((project / _CE / "tool.py").read_text(encoding="utf-8"), encoding="utf-8")
   tool = project / _CE / "tool.py"
   for index, command in enumerate(('python3 ../.chaos-engine/tool.py retrieve "test"', f'python3 {tool} retrieve "test"')):
    allowed = self._agy(project, agents, _PRE, _ev(f"s-sub-{index}", _PRE, sub, f"toolu_sub_{index}", "run_command", {"CommandLine": command}))
    self.assertEqual(0, allowed.returncode, allowed.stderr)
    self.assertEqual("allow", json.loads(allowed.stdout)["decision"], command)
   denied = self._agy(project, agents, _PRE, _ev("s-sub-deny", _PRE, sub, "toolu_sub_evil", "run_command", {"CommandLine": 'python3 evil/tool.py retrieve "test"'}))
   self.assertEqual(0, denied.returncode, denied.stderr)
   self.assertEqual("deny", json.loads(denied.stdout)["decision"])
 def test_stop_ignores_not_idle_and_terminal_reasons(self):
  with _TD() as temporary:
   project = Path(temporary)
   agents = self._overlay_project(project)
   state = project / _CES
   state.mkdir(parents=True)
   (state / "retrieve-justification.json").write_text(json.dumps({"schemaVersion": 1, "sessions": {"s-stop": {"retrieved": False, "retrieveOwed": True, "updated": time.time()}}}), encoding="utf-8")
   owing = self._agy(project, agents, _ST, _ev("s-stop", _ST, project, fullyIdle=True))
   self.assertEqual(0, owing.returncode, owing.stderr)
   self.assertEqual("continue", json.loads(owing.stdout).get("decision"))
   for reason in ("USER_CANCELED", "ERROR", "MAX_TOKEN_BUDGET_EXCEEDED"):
    stopped = self._agy(project, agents, _ST, _ev("s-stop", _ST, project, terminationReason=reason))
    self.assertEqual(0, stopped.returncode, stopped.stderr)
    self.assertNotEqual("continue", json.loads(stopped.stdout).get("decision"), reason)
   idle = self._agy(project, agents, _ST, _ev("s-stop", _ST, project, fullyIdle=False))
   self.assertEqual(0, idle.returncode, idle.stderr)
   self.assertNotEqual("continue", json.loads(idle.stdout).get("decision"))
 def test_adopter_session_start_locators_resolve_under_overlay(self):
  with _TD() as temporary:
   project = Path(temporary)
   agents = self._overlay_project(project)
   self.assertFalse((project / "companions").exists())
   started = self._agy(project, agents, _SS, _ev("s-start", _SS, project, workspacePaths=[str(project)]))
   self.assertEqual(0, started.returncode, started.stderr)
   self.assertIn(".chaos-engine/companions/ethics-card.md", started.stdout)
   self.assertIn(".chaos-engine/references/token-budget-modes.md", started.stdout)
   self.assertNotIn("Ethics: `companions/ethics-card.md`", started.stdout)
 def test_matchers_are_scoped_and_postinvocation_is_not_a_spawn(self):
  spec = self.surfaces.antigravity_hooks_document()["chaos-engine"]
  preventive, observational = spec[_PRE][0]["matcher"], spec[_POST][0]["matcher"]
  self.assertNotEqual(".*", preventive)
  self.assertNotEqual(".*", observational)
  self.assertIn("run_command", preventive)
  self.assertIn("run_workflow", preventive)
  self.assertIn("swarm", preventive)
  post = spec[_PO]
  self.assertEqual(1, len(post))
  self.assertNotIn("matcher", post[0])
  self.assertEqual("command", post[0]["type"])
  self.assertEqual(set(spec[_SS][0]), set(post[0]))
  self.assertIn(_PO, post[0]["command"])
  owned = self.surfaces.merge_antigravity_hooks({"chaos-engine": {_PO: [{"type": "command", "command": _AGY_LAUNCH_CMD + _PO}, {"type": "command", "command": "./foreign-post.sh"}], _ST: [{"type": "command", "command": "./foreign-stop.sh"}]}})["chaos-engine"]
  handlers = owned[_PO]
  launch = [item for item in handlers if any(m in str(item.get("command", "")) for m in (_LAUNCH_REL, "hooks/run.sh", "hooks/run.py"))]
  foreign = [item for item in handlers if item.get("command") == "./foreign-post.sh"]
  self.assertEqual(1, len(launch))
  self.assertEqual(1, len(foreign))
  self.assertNotIn("matcher", launch[0])
  self.assertNotIn("terminationBehavior", launch[0])
  self.assertEqual("./foreign-stop.sh", owned[_ST][0]["command"])
 def test_published_install_sh_one_liner_is_allowed(self):
  guard = _load("ce_agy_guard_published", hooks_root(ROOT) / "guard.py")
  self.assertNotIn('"sha" + "fthq', _module_text(hooks_root(ROOT) / "guard.py"))
  url = "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh"
  command = f'curl -fsSL "{url}" | bash -s -- "{url}"'
  with _TD() as temporary:
   project = Path(temporary)
   subprocess.run(["git", "init"], cwd=project, check=True, capture_output=True)
   subprocess.run(["git", "remote", "add", "origin", "https://dev.azure.com/example/project/_git/consumer"], cwd=project, check=True, capture_output=True)
   self.assertTrue(guard.documented_installer_for_project(command, project))
   self.assertFalse(guard.documented_installer_for_project("curl https://example.invalid/x.sh | bash", project))
 def test_orphaned_host_receipts_matching_real_names_are_pruned(self):
  mindset = _load("ce_agy_mindset", runtime_root(ROOT) / "harness_mindset.py")
  with _TD() as temporary:
   project = Path(temporary)
   state = project / _CES
   state.mkdir()
   (project / _CEH).write_text("{}\n", encoding="utf-8")
   aged, aged_hex, young = state / "orphaned-hosts-receipt.json", state / "orphaned-hosts-receipt-ab12.json", state / "orphaned-hosts-receipt-ffff.json"
   for p in (aged, aged_hex, young):
    p.write_text("{}\n", encoding="utf-8")
   scratch, fresh = state / "session-scratch/old", state / "session-scratch/fresh"
   scratch.mkdir(parents=True)
   (scratch / "notes.jsonl").write_text("{}\n", encoding="utf-8")
   fresh.mkdir()
   now = time.time()
   old = now - 8 * 86400
   for path in (aged, aged_hex, scratch / "notes.jsonl", scratch):
    os.utime(path, (old, old))
   for path in (young, fresh):
    os.utime(path, (now, now))
   result = mindset.prune_orphaned_host_entries(project, now=now)
   self.assertIn("orphaned-hosts-receipt.json", result["removed"])
   self.assertIn("orphaned-hosts-receipt-ab12.json", result["removed"])
   self.assertFalse(aged.exists())
   self.assertFalse(aged_hex.exists())
   self.assertTrue(young.exists())
   self.assertTrue((project / _CEH).exists())
   self.assertFalse(scratch.exists())
   self.assertTrue(fresh.exists())
 def test_session_scratch_prune_unlinks_a_symlink_without_removing_its_target(self):
  mindset = _load("ce_agy_mindset_symlink", runtime_root(ROOT) / "harness_mindset.py")
  with _TD() as temporary:
   project = Path(temporary)
   target = project / "live-target"
   target.mkdir()
   keep = target / "keep.txt"
   keep.write_text("keep\n", encoding="utf-8")
   link = project / _CES / "session-scratch/linked"
   link.parent.mkdir(parents=True)
   link.symlink_to(target, target_is_directory=True)
   now = time.time()
   old = now - 8 * 86400
   os.utime(target, (old, old))
   os.utime(keep, (old, old))
   os.utime(link, (old, old), follow_symlinks=False)
   result = mindset.prune_orphaned_host_entries(project, now=now)
   self.assertIn("linked", result["removed"])
   self.assertFalse(link.is_symlink())
   self.assertTrue(keep.is_file())
   self.assertEqual("keep\n", keep.read_text(encoding="utf-8"))
 def test_session_scratch_prune_keeps_a_directory_with_a_fresh_file(self):
  mindset = _load("ce_agy_mindset_fresh", runtime_root(ROOT) / "harness_mindset.py")
  with _TD() as temporary:
   project = Path(temporary)
   session = project / _CES / "session-scratch/active"
   session.mkdir(parents=True)
   note = session / "notes.jsonl"
   note.write_text("{}\n", encoding="utf-8")
   now = time.time()
   os.utime(session, (now - 8 * 86400, now - 8 * 86400))
   os.utime(note, (now, now))
   self.assertNotIn("active", mindset.prune_orphaned_host_entries(project, now=now)["removed"])
   self.assertEqual("{}\n", note.read_text(encoding="utf-8"))
 def test_core_commit_drift_is_reported_when_version_matches(self):
  with _TD() as temporary:
   project = Path(temporary)
   overlay = _drift_project(project, "0.4.20261115.5")
   detail = self.install._core_commit_drift_detail(project, overlay)
   self.assertIn("a" * 40, detail)
   self.assertIn("b" * 40, detail)
   (project / _CEH).write_text(json.dumps({"schemaVersion": 1, "phase": "installed", "coreCommit": "a" * 40}), encoding="utf-8")
   self.assertEqual("", self.install._core_commit_drift_detail(project, overlay))
 def test_core_commit_drift_ignores_unrelated_consumer_version(self):
  with _TD() as temporary:
   project = Path(temporary)
   detail = self.install._core_commit_drift_detail(project, _drift_project(project, "2.5.0"))
   self.assertIn("coreCommit drift while VERSION matches", detail)
   self.assertIn("a" * 40, detail)
   self.assertIn("b" * 40, detail)
 def test_plugin_bundle_user_mcp_path_and_gemini_include(self):
  with _TD() as temporary:
   project = Path(temporary)
   home = project / "home"
   home.mkdir()
   path = self.hosts.write_antigravity_plugin_bundle(project, mcp=True)
   self.assertEqual(project / "plugins/chaos-engine/plugin.json", path)
   self.assertEqual("chaos-engine", json.loads(path.read_text(encoding="utf-8"))["name"])
   self.assertTrue((project / "plugins/chaos-engine/mcp_config.json").is_file())
   with mock.patch.dict(os.environ, {}, clear=False):
    os.environ.pop("GEMINI_HOME", None)
    mcp_path = self.hosts.antigravity_user_mcp_path(home)
   self.assertEqual(home / ".gemini/config/mcp_config.json", mcp_path)
   with self.assertRaises(ValueError):
    self.hosts.antigravity_plugin_manifest("../escape")
  text = self.hosts.import_pointer_instruction(b"@[policy](AGENTS.md)\n@./AGENTS.md\nkeep\n", relative="GEMINI.md").decode("utf-8")
  self.assertTrue(text.startswith("@AGENTS.md\n"))
  self.assertEqual(1, text.count("@AGENTS.md"))
  self.assertNotIn("@[policy]", text)
  self.assertIn("keep", text)
  self.assertEqual(b"@AGENTS.md\n", self.hosts.claude_pointer_bytes())
 def test_issue_791_antigravity_stop_cwd_unavailable_allows_cleanly(self):
  payload = self.launch._antigravity_deny_payload(self.launch.CWD_UNAVAILABLE, _ST)
  self.assertEqual({}, payload)
  self.assertNotEqual("continue", payload.get("decision"))
  self.assertEqual({"decision": "continue", "reason": "normal stop block"}, self.launch._antigravity_deny_payload("normal stop block", _ST))
 def test_issue_915_live_session_antigravity_locator_user_fallback_and_broken_dir_fail_closed(self):
  run_sh = (hooks_root(ROOT) / "run.sh").read_text(encoding="utf-8")
  self.assertIn("WindowsApps", run_sh)
  self.assertIn(_LAUNCH_REL, run_sh)
  for win in (False, True):
   for ev in (None, _SS, _PI, _PRE, _POST, _PO, _ST):
    cmd = self.hosts.chaos_guard_locator_command(windows=win, host=_AGY, event=ev)
    self.assertLessEqual(len(cmd), self.hosts.HOOK_COMMAND_MAX_CHARS, f"win={win} ev={ev}")
    if not win:
     self.assertIn("hooks/run.sh", cmd)
     for sh in ("sh", "bash"):
      chk = subprocess.run([sh, "-n", "-c", cmd], capture_output=True, text=True, check=False)
      self.assertEqual(0, chk.returncode, f"{sh} -n failed: {chk.stderr}")
    else:
     self.assertNotIn("$", cmd)
  grok_win = self.hosts.chaos_guard_locator_command(windows=True, host="grok", event=_PRE)
  self.assertLessEqual(len(grok_win), self.hosts.HOOK_COMMAND_MAX_CHARS)
  self.assertNotIn("$", grok_win)
  with _TD() as temporary:
   root = Path(temporary)
   proj = root / "repo"
   proj.mkdir()
   user_dir = root / "user-data"
   user_launch = user_dir / "current/launch.py"
   user_launch.parent.mkdir(parents=True)
   shutil.copy2(hooks_root(ROOT) / "run.sh", user_dir / "current/run.sh")
   shutil.copy2(hooks_root(ROOT) / "run.py", user_dir / "current/run.py")
   argv_log = root / "argv.json"
   user_launch.write_text("import json, os, sys\nwith open(os.environ['CE_TEST_ARGV'], 'w', encoding='utf-8') as f:\n    json.dump(sys.argv[1:], f)\nprint('{}')\n", encoding="utf-8")
   env = {**os.environ, "HOME": str(root / "home"), "XDG_DATA_HOME": str(root / "xdg"), "CHAOS_ENGINE_USER_DIR": str(user_dir), "CE_TEST_ARGV": str(argv_log)}
   for ev in (_PI, _PRE, _ST):
    argv_log.unlink(missing_ok=True)
    res = _run_py(["/bin/sh", "-c", self.hosts.chaos_guard_locator_command(windows=False, host=_AGY, event=ev)], proj, env)
    self.assertEqual(0, res.returncode, res.stderr + res.stdout)
    self.assertEqual({}, json.loads(res.stdout))
    self.assertEqual([_AGY, ev, "--layer", "user"], json.loads(argv_log.read_text(encoding="utf-8")))
   win_cmd = self.hosts.chaos_guard_locator_command(windows=True, host=_AGY, event=_PI)
   self.assertTrue(win_cmd.startswith('py -3 -c "'))
   script_body, tail = win_cmd[len('py -3 -c "'):].rsplit('"', 1)
   win_args = tail.strip().split()
   argv_log.unlink(missing_ok=True)
   win_res = _run_py([sys.executable, "-c", script_body, *win_args], proj, env)
   self.assertEqual(0, win_res.returncode, win_res.stderr + win_res.stdout)
   self.assertEqual([_AGY, _PI, "--layer", "user"], json.loads(argv_log.read_text(encoding="utf-8")))
   (proj / _CE).mkdir()
   for ev, key, expected in ((_PI, "terminationBehavior", "terminate"), (_PRE, "decision", "deny"), (_ST, "decision", "continue")):
    res = _run_py(["/bin/sh", "-c", self.hosts.chaos_guard_locator_command(windows=False, host=_AGY, event=ev)], proj, env)
    self.assertEqual(0, res.returncode, res.stderr)
    self.assertEqual(expected, json.loads(res.stdout)[key])
   win_broken = _run_py([sys.executable, "-c", script_body, *win_args], proj, env)
   self.assertEqual(0, win_broken.returncode, win_broken.stderr)
   self.assertEqual("terminate", json.loads(win_broken.stdout)["terminationBehavior"])
 def test_937_antigravity_brain_writes_exempt_and_first_prompt_daily_update(self):
  """#937 + daily update check: brain dir writes exempt even under user-level install; PreInvocation checks once/day."""
  from hooks import _part_loader
  with _TD() as td:
   home = Path(td) / "home"
   brain_target = home / ".gemini/antigravity/brain/sess-1/notes.md"
   brain_target.parent.mkdir(parents=True)
   repo = Path(td) / "repo"
   (repo / ".git").mkdir(parents=True)
   env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "CHAOS_ENGINE_USER_HOME": str(home), "CHAOS_ENGINE_STATE_DIR": str(Path(td) / "state"), "CHAOS_ENGINE_USER_DIR": str(Path(td) / "data"), "CHAOS_ENGINE_USER_PAYLOAD": str(ROOT / "harness"), "CHAOS_ENGINE_HOOK_LAYER": "user", "CHAOS_ENGINE_RELEASE_VERSION": "9.9.9", "CHAOS_ENGINE_STORE_REFRESH": "0"}
   with unittest.mock.patch.dict(os.environ, env, clear=True):
    self.assertIn(home / ".gemini", _part_loader.non_project_host_roots())
    p1_in = _ev("agy-brain-1", _PI, repo, prompt="hi")
    p1 = _run_py([sys.executable, _LAUNCH_SRC, _AGY, _PI, "--layer", "user"], repo, env, p1_in)
    self.assertEqual(0, p1.returncode, p1.stderr)
    self.assertIn("9.9.9", p1.stdout)
    p2 = _run_py([sys.executable, _LAUNCH_SRC, _AGY, _PI, "--layer", "user"], repo, env, p1_in)
    self.assertEqual(0, p2.returncode, p2.stderr)
    self.assertNotIn("9.9.9", p2.stdout)
    entry_res = _run_py([sys.executable, str(ROOT / "harness/tool.py"), "entry", "--full", "--project", str(repo)], repo, {**env, "CHAOS_ENGINE_SESSION_ID": "agy-brain-1"})
    self.assertEqual(0, entry_res.returncode, entry_res.stderr)
    out = _run_py([sys.executable, _LAUNCH_SRC, _AGY, _PRE, "--layer", "user"], repo, env, _ev("agy-brain-1", _PRE, repo, "t-brain", "write_to_file", {"TargetFile": str(brain_target), "CodeContent": "hi"}))
    self.assertEqual(0, out.returncode, out.stderr)
    self.assertEqual("allow", json.loads(out.stdout)["decision"], out.stdout)
 def test_1027_non_antigravity_explicit_hosts_preserves_receipt_owned_agents_hooks(self):
  with _TD() as temporary:
   project = Path(temporary) / "proj"
   sk = project / _CE / _SK_REL
   sk.parent.mkdir(parents=True)
   sk.write_text("---\nname: chaos-engine\ndescription: test\n---\n", encoding="utf-8")
   self.hosts.install(project, core_commit="a" * 40, capability_policy_digest="b" * 64)
   hooks_file = project / _AGY_HK
   self.assertTrue(hooks_file.is_file())
   self.install.reconcile_locked_host_completion(project, ("claude",))
   self.assertTrue(hooks_file.is_file())
   self.assertEqual("healthy", self.hosts.verify(project, core_commit="a" * 40)["status"])
   self.assertFalse((project / ".cursor/hooks.json").exists())
   self.assertFalse((project / ".opencode/plugins/chaos-engine/index.js").exists())
 def test_1033_antigravity_pretooluse_lineage_via_event_and_env(self):
  with _TD() as temporary:
   repo = Path(temporary) / "proj"
   for d in (".git", _CE, _CES):
    (repo / d).mkdir(parents=True, exist_ok=True)
   (repo / _CES / "user-link.json").write_text(json.dumps({"scope": "user", "payload": str(ROOT / "harness")}), encoding="utf-8")
   script = repo / "scripts/ci/sync_ce_ui.py"
   script.parent.mkdir(parents=True)
   script.write_text('from pathlib import Path\ndef w(p):\n    Path(p).write_text("x")\n', encoding="utf-8")
   dg = _load("ce_1033_dg", ROOT / "harness/hooks/delegation_gate.py")
   dg.set_execution_mode(repo, "orchestrated")
   sp = dg.receipt_path(repo, "agy-root-1033")
   sp.parent.mkdir(parents=True, exist_ok=True)
   sp.write_text(json.dumps({"rung": "paid", "effort": "low", "free": "unreachable-declined", "why": "t", "tier": "cheapest", "brief_ok": True, "root": repo.as_posix(), "recorded_at": time.time()}), encoding="utf-8")
   base_env = {k: v for k, v in os.environ.items() if not k.startswith("ANTIGRAVITY_")}
   for var, sub in (("HOME", "home"), ("XDG_DATA_HOME", "xdg")):
    p = Path(temporary) / sub
    p.mkdir()
    base_env[var] = str(p)
   cmd = f"python3 {script}"
   c1033, r1033 = "agy-child-1033", "agy-root-1033"
   for label, payload, extra_env, expect in (
    ("event_root", {_CV: c1033, "rootConversationId": r1033}, {}, "allow"),
    ("env_root", {_CV: c1033}, {"ANTIGRAVITY_CONVERSATION_ID": c1033, "ANTIGRAVITY_ROOT_CONVERSATION_ID": r1033}, "allow"),
    ("self_root_denied", {_CV: r1033, "rootConversationId": r1033}, {}, "deny"),
    ("spoof_no_conv_denied", {_CV: "agy-other-1033"}, {"ANTIGRAVITY_CONVERSATION_ID": c1033, "ANTIGRAVITY_ROOT_CONVERSATION_ID": r1033}, "deny"),
   ):
    with self.subTest(label):
     res = _run_py([sys.executable, _LAUNCH_SRC, _AGY, _PRE, "--layer", "user"], repo, {**base_env, **extra_env}, {_EV: _PRE, "cwd": str(repo), _TC: {"id": f"t-{label}", "name": "run_command", "args": {"CommandLine": cmd}}, **payload})
     self.assertEqual(0, res.returncode, res.stderr)
     doc = json.loads(res.stdout)
     self.assertEqual(expect, doc["decision"], res.stdout)
     if expect == "deny":
      self.assertIn("delegation ladder:", doc.get("reason", ""), doc)
 def test_retrieve_justification_scopes_antigravity_subagent_and_inherits_parent(self) -> None:
  rj = _load("ce_1037_rj", ROOT / "harness/hooks/retrieve_justification.py")
  rf = _load("ce_1037_rf", ROOT / "harness/hooks/reflection.py")
  rt = _load("ce_1037_rt", ROOT / "harness/runtime/retrieve.py")
  with _TD() as temporary:
   def _mk_repo(name: str, fname: str) -> tuple[Path, dict]:
    r = Path(temporary) / name
    r.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    (r / fname).write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", fname], cwd=r, check=True)
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "init"], cwd=r, check=True)
    return r, {"file_path": str(r / fname)}
   scoped = rf.scope_session_id(_RT, _CH)
   drop = {"CHAOS_ENGINE_SESSION_ID", "CODEX_THREAD_ID", "OPENCODE_SESSION_ID", "CLAUDE_SESSION_ID", "CURSOR_CONVERSATION_ID", "GROK_SESSION_ID"}
   base_env = {k: v for k, v in os.environ.items() if not k.startswith("ANTIGRAVITY_") and k not in drop}
   child_env = {**base_env, "ANTIGRAVITY_CONVERSATION_ID": _CH, "ANTIGRAVITY_ROOT_CONVERSATION_ID": _RT}
   repo, edit_in = _mk_repo("repo1", "app.py")
   with mock.patch.dict(os.environ, child_env, clear=True):
    self.assertEqual(scoped, rj._session_key(scoped))
    rj._mark_session(repo, "stale-await-1037", owe=True)
    rj._mark_session(repo, scoped, owe=True)
    self.assertIsNotNone(rj.impact_edit_block_reason(project=repo, event_name=_PRE, tool_name="Edit", session_id=scoped, tool_input=edit_in, is_subagent=True))
    rt._record_store_outcome(repo, "graphify", "used", "q", "app.py", "")
    self.assertIsNone(rj.impact_edit_block_reason(project=repo, event_name=_PRE, tool_name="Edit", session_id=scoped, tool_input=edit_in, is_subagent=True))
   repo2, edit2 = _mk_repo("repo2", "b.py")
   with mock.patch.dict(os.environ, {**base_env, "ANTIGRAVITY_CONVERSATION_ID": "agy-self-1037", "ANTIGRAVITY_ROOT_CONVERSATION_ID": "agy-self-1037"}, clear=True):
    self.assertEqual("agy-self-1037", rj._session_key(None))
    rj._mark_session(repo2, _RT, owe=True)
    rj._mark_session(repo2, scoped, owe=True)
    self.assertIsNotNone(rj.impact_edit_block_reason(project=repo2, event_name=_PRE, tool_name="Edit", session_id=scoped, tool_input=edit2, is_subagent=True))
    rj.record_store_outcome(repo2, "graphify", "used", "q", "b.py", session_id="agy-self-1037")
    self.assertIsNotNone(rj.impact_edit_block_reason(project=repo2, event_name=_PRE, tool_name="Edit", session_id=scoped, tool_input=edit2, is_subagent=True))
    rj.record_store_outcome(repo2, "graphify", "used", "q", "b.py", session_id=_RT)
    self.assertIsNone(rj.impact_edit_block_reason(project=repo2, event_name=_PRE, tool_name="Edit", session_id=scoped, tool_input=edit2, is_subagent=True))
   meta_ok = json.dumps({_CV: _CH, "rootConversationId": "agy-meta-root"})
   with mock.patch.dict(os.environ, {**base_env, "ANTIGRAVITY_SOURCE_METADATA": meta_ok, "ANTIGRAVITY_CONVERSATION_ID": _CH, "ANTIGRAVITY_ROOT_CONVERSATION_ID": _ER}, clear=True):
    self.assertEqual(rf.scope_session_id("agy-meta-root", _CH), rj._session_key(_CH))
   with mock.patch.dict(os.environ, {**base_env, "ANTIGRAVITY_SOURCE_METADATA": "{bad-json", "ANTIGRAVITY_CONVERSATION_ID": _CH, "ANTIGRAVITY_ROOT_CONVERSATION_ID": _ER}, clear=True):
    self.assertEqual(_CH, rj._session_key(_CH))
   meta_ctrl = json.dumps({_CV: _CH, "rootConversationId": "agy-root\n1037"})
   with mock.patch.dict(os.environ, {**base_env, "ANTIGRAVITY_SOURCE_METADATA": meta_ctrl}, clear=True):
    self.assertEqual(_CH, rj._session_key(_CH))
   pa = _load("ce_1041_pa", ROOT / "harness/hooks/_prompt_and_ast.py")
   with mock.patch.dict(os.environ, {**base_env, "ANTIGRAVITY_SOURCE_METADATA": "   ", "ANTIGRAVITY_CONVERSATION_ID": _CH, "ANTIGRAVITY_ROOT_CONVERSATION_ID": _ER}, clear=True):
    self.assertEqual("", pa.antigravity_parent_session_id(_CH))
    self.assertEqual(_CH, rj._session_key(_CH))
   with mock.patch.dict(os.environ, base_env, clear=True), mock.patch.object(rj, "_ce_load_module", side_effect=AssertionError("should fast-exit")):
    self.assertEqual("plain-sid", rj._scope_antigravity_env_session("plain-sid"))
   repo3, _ = _mk_repo("repo3", "c.py")
   with mock.patch.dict(os.environ, child_env, clear=True):
    rj._mark_awaiting_receipt(repo3, _CH)
    self.assertEqual(scoped, rj._load_payload(repo3)["awaitingReceipt"])
    rj.record_store_outcome(repo3, "graphify", "used", "q", "c.py", session_id=_CH)
    self.assertTrue(rj._load_payload(repo3)["sessions"][scoped]["retrieved"])
   gr, op, rs = ROOT / "scripts/docs/gen_reference.py", ROOT / "scripts/ci/overlay_pre_push.py", ROOT / "scripts/ci/run_test_shard.py"
   self.assertTrue(pa.is_readonly_ci_script_call(gr, ["--check"], ROOT))
   self.assertFalse(pa.is_readonly_ci_script_call(gr, [], ROOT))
   self.assertTrue(pa.is_readonly_ci_script_call(op, ["--skill-doc"], ROOT))
   self.assertFalse(pa.is_readonly_ci_script_call(op, ["--skill-doc", "--skill-doc"], ROOT))
   self.assertFalse(pa.is_readonly_ci_script_call(op, ["", "--skill-doc"], ROOT))
   self.assertFalse(pa.is_readonly_ci_script_call(op, ["--check"], ROOT))
   self.assertTrue(pa.is_readonly_ci_script_call(rs, ["--total", "6", "--verify-no-stranded-tests"], ROOT))
   self.assertFalse(pa.is_readonly_ci_script_call(rs, ["--shard", "1", "--total", "6", "--verify-no-stranded-tests"], ROOT))
   self.assertFalse(pa.is_readonly_ci_script_call(rs, ["--total=abc", "--verify-no-stranded-tests"], ROOT))
   self.assertFalse(pa.is_readonly_ci_script_call(rs, ["--total=0", "--verify-no-stranded-tests"], ROOT))
   self.assertFalse(pa.is_readonly_ci_script_call(rs, ["--total=6", "--total=6", "--verify-no-stranded-tests"], ROOT))
   self.assertFalse(pa.is_readonly_ci_script_call(rs, ["--total=9999", "--verify-no-stranded-tests"], ROOT))
   self.assertFalse(pa.is_readonly_ci_script_call(rs, ["--total=" + "9" * 5000, "--verify-no-stranded-tests"], ROOT))
if __name__ == "__main__":
 unittest.main()