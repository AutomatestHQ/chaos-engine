"""Issue #627 residuals: SAC shims, policy degrade, uv sentinel, macOS, Linux."""
from __future__ import annotations
from tests.support import ROOT, _TD, load_mod, runtime_root, _rt, _wt
import os
import subprocess
import unittest
import unittest.mock as mock
from pathlib import Path
CONTROLLER = runtime_root(ROOT) / "dependencies.py"
def load_controller(): return load_mod('ce_issue_627_dependencies', CONTROLLER, register=False)
class ResidualDepsTest(unittest.TestCase):
 def setUp(self):
  self.module = load_controller()
 def test_existing_cmd_shim_wins_under_sac(self):
  module = self.module
  with _TD() as temporary:
   scripts = Path(temporary)
   launcher = scripts / "graphify.exe"
   cmd = scripts / "graphify.cmd"
   launcher.write_bytes(b"")
   _wt(cmd, "@echo off\r\n")
   def run(argv, **kwargs):
    if argv[0] == str(launcher):
     error = OSError("blocked")
     error.winerror = 4551
     raise error
    return subprocess.CompletedProcess(argv, 0, stdout="graphify 0.1\n", stderr="")
   probed = module.probe_account_dependency("graphify", str(launcher), {"probe": ["graphify", "--version"]}, runner=run)
  self.assertTrue(probed["healthy"])
  self.assertEqual([str(cmd)], probed["launcherFallback"])
 def test_cmd_shim_written_for_optional_store(self):
  module = self.module
  with _TD() as temporary:
   launcher = Path(temporary) / "mempalace.exe"
   launcher.write_bytes(b"")
   python = Path(temporary) / "python.exe"
   python.write_bytes(b"")
   shim = module.write_optional_store_cmd_shim(str(launcher), str(python))
   self.assertEqual(str(launcher.with_suffix(".cmd")), shim)
   self.assertIn("-m mempalace", _rt(Path(shim)))
 def test_policy_block_is_degraded_and_nonfatal(self):
  module = self.module
  local = {"mempalace": {"healthy": False, "classification": "code-integrity-blocked", "sacFallbackExhausted": True, }}
  remaining = module.release_optional_store_blocks(local, ["mempalace", "uv"])
  self.assertEqual(["uv"], remaining)
  self.assertEqual("degraded-policy-blocked", local["mempalace"]["classification"])
  self.assertEqual("advisory", local["mempalace"]["taskImpact"])
 def test_only_system_sets_empty_uv_python_install_dir(self):
  module = self.module
  module._ADOPTED_SYSTEM_PYTHON = None
  with mock.patch.dict(os.environ, {"UV_PYTHON_PREFERENCE": "only-system"}, clear=False):
   os.environ.pop("UV_PYTHON_INSTALL_DIR", None)
   with mock.patch.object(module, "windows_app_control_enforced", return_value=False), \
     mock.patch.object(module, "_resolve_account_python", return_value=(r"C:\Python314\python.exe", "Valid", "only-system")):
    chosen = module._system_python_before_uv_download({"runtimes": {}}, "windows")
   self.assertEqual("", os.environ.get("UV_PYTHON_INSTALL_DIR"))
   self.assertEqual(r"C:\Python314\python.exe", chosen[0])
 def test_darwin_search_path_prefers_homebrew(self):
  module = self.module
  with _TD() as temporary, \
    mock.patch.object(module.sys, "platform", "darwin"), \
    mock.patch.object(module.Path, "home", return_value=Path(temporary)), \
    mock.patch.dict(os.environ, {"PATH": "/usr/bin"}, clear=False):
   real = Path.is_dir
   def is_dir(self):
    if str(self) in {"/opt/homebrew/bin", "/usr/local/bin"}:
     return True
    return real(self)
   with mock.patch.object(Path, "is_dir", is_dir):
    search = module._account_search_path().split(os.pathsep)
  self.assertEqual("/opt/homebrew/bin", search[0])
  self.assertIn("/usr/local/bin", search[:3])
 def test_clt_stub_is_not_a_real_python(self):
  module = self.module
  with mock.patch.object(module.sys, "platform", "darwin"), \
    mock.patch.object(Path, "read_bytes", return_value=b"#!/bin/sh\nxcode-select --install\n"):
   self.assertEqual("clt-stub", module.executable_probe_kind("/usr/bin/python3"))
  self.assertEqual("real", module.executable_probe_kind("/usr/local/bin/python3"))
 def test_quarantine_clear_is_best_effort(self):
  module = self.module
  with _TD() as temporary:
   target = Path(temporary) / "uv"
   target.write_bytes(b"")
   with mock.patch.object(module.sys, "platform", "darwin"), \
     mock.patch.object(module.shutil, "which", return_value="/usr/bin/xattr"), \
     mock.patch.object(module.subprocess, "run", side_effect=OSError("no xattr")) as run:
    module.clear_macos_quarantine(target)
  self.assertEqual(1, run.call_count)
  self.assertIn("com.apple.quarantine", run.call_args.args[0])
 def test_linux_provider_falls_back_past_apt_and_dnf(self):
  module = self.module
  def which(name):
   return "/usr/bin/pacman" if name == "pacman" else None
  self.assertEqual("pacman", module.detected_package_provider("linux", which=which))
 def test_npm_prefix_is_process_env(self):
  module = self.module
  seen = {}
  def runner(command, **kwargs):
   if command[1:] == ["config", "get", "prefix"]:
    return subprocess.CompletedProcess(command, 0, stdout="/usr/local\n", stderr="")
   seen["env"] = kwargs.get("env")
   return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
  with _TD() as raw, \
    mock.patch.object(module.Path, "home", return_value=Path(raw)), \
    mock.patch.object(module.os, "access", return_value=False), \
    mock.patch.dict(os.environ, {}, clear=False):
   os.environ.pop("NPM_CONFIG_PREFIX", None)
   prefix = module.require_user_writable_npm_prefix("/usr/bin/npm", Path(raw), runner=runner)
   module._run_account_command(["/usr/bin/npm", "install", "-g", "memory"], Path(raw), runner=runner)
   self.assertEqual(str(prefix), os.environ.get("NPM_CONFIG_PREFIX"))
   self.assertEqual(str(prefix), seen["env"]["NPM_CONFIG_PREFIX"])
 def test_discover_module_fallback_materializes_cmd_shim_1376(self):
  m = self.module
  spec = {"schemaVersion": 3, "dependencies": {"graphify": {"executables": ["graphify"], "probe": ["graphify", "--version"]}}}
  with _TD() as td:
   d = Path(td); exe = d / "graphify.exe"; py = d / "python.exe"; exe.write_bytes(b""); py.write_bytes(b"")
   probed = {"healthy": True, "version": "0.1", "detail": "ok", "launcherFallback": [str(py), "-m", "graphify"]}
   with mock.patch.object(m, "load_greenlit_commands", return_value={}), \
     mock.patch.object(m, "publish_user_tool_paths"), \
     mock.patch.object(m, "_which_account_command", return_value=str(exe)), \
     mock.patch.object(m, "probe_account_dependency", return_value=probed):
    comps, cmds = m.discover_account_commands(spec)
    self.assertEqual(str(exe.with_suffix(".cmd").resolve()), cmds["graphify"])
    self.assertNotEqual(str(py.resolve()), cmds["graphify"])
    self.assertEqual(cmds["graphify"], comps["graphify"]["executable"])
    self.assertIn("-m graphify", _rt(exe.with_suffix(".cmd")))
    with mock.patch.object(m, "write_optional_store_cmd_shim", return_value=None):
     comps2, cmds2 = m.discover_account_commands(spec)
    self.assertEqual(str(exe.resolve()), cmds2["graphify"])
    self.assertNotEqual(str(py.resolve()), cmds2["graphify"])
    self.assertEqual(str(exe.resolve()), comps2["graphify"]["executable"])
 def test_python_exe_store_commands_and_empty_output_1376(self):
  m = self.module
  with _TD() as td:
   proj = Path(td); py = proj / "python.exe"; py.write_bytes(b"")
   plan = m.project_setup_plan(proj, {"graphify": str(py)})
   self.assertEqual([[str(py), "-m", "graphify", "extract", ".", "--code-only"]], plan)
   mp_init = m.mempalace_project_cli(str(py), "init", proj)
   mp_mine = m.mempalace_project_cli(str(py), "mine", proj)
   self.assertEqual([str(py), "-m", "mempalace", "--palace"], mp_init[:4])
   self.assertEqual("init", m.mempalace_project_setup_action(mp_init))
   self.assertEqual("mine", m.mempalace_project_setup_action(mp_mine))
   self.assertIsNone(m.mempalace_project_setup_action([str(py), "-m", "other", "init", "."]))
   err = m._AccountCommandError("no process output", stderr="", stdout="")
   self.assertTrue(m.is_graphify_empty_output([str(proj / "graphify.cmd"), "extract", "."], err))
   self.assertTrue(m.is_graphify_empty_output([str(py), "-m", "graphify", "extract", "."], err))
   self.assertFalse(m.is_graphify_empty_output([str(py), "-m", "other", "extract", "."], err))
   calls = []
   def run(cmd, **_kw):
    calls.append(list(cmd))
    return subprocess.CompletedProcess(cmd, 0, stdout="0.1\n", stderr="") if "--version" in cmd else subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
   with mock.patch.object(m, "record_known_flake"):
    m._run_project_setup_command([str(py), "-m", "graphify", "extract", "."], proj, runner=run)
   self.assertEqual([str(py), "-m", "graphify", "--version"], calls[-1])
 def test_r1_cmd_c_sac_cmd_fallback_and_unhealthy_discovery(self):
  m = self.module
  with _TD() as td:
   scripts = Path(td) / "graphifyy" / "Scripts"
   scripts.mkdir(parents=True)
   exe, cmd, py = scripts / "graphify.exe", scripts / "graphify.cmd", scripts / "python.exe"
   exe.write_bytes(b""); py.write_bytes(b""); _wt(cmd, "@echo off\r\n")
   seen = []
   def run_nt(argv, **_kw):
    seen.append(list(argv))
    if argv[0] == str(exe):
     err = OSError("blocked"); err.winerror = 4551; raise err
    return subprocess.CompletedProcess(argv, 0, stdout="graphify 0.1\n", stderr="")
   with mock.patch.object(m.os, "name", "nt"), mock.patch.object(m, "_account_search_path", return_value=""), mock.patch.object(m, "_unsigned_launcher_prefixes", return_value=[[str(cmd)]]), mock.patch.object(m, "_probe_graphify_extra_import", return_value=None):
    probed = m.probe_account_dependency("graphify", str(exe), {"probe": ["graphify", "--version"]}, runner=run_nt)
   self.assertTrue(probed["healthy"])
   self.assertEqual(["cmd", "/c", str(cmd), "--version"], seen[-1])
   self.assertEqual([str(py), "-m", "graphify", "--version"], m._module_launch_fallback([str(cmd), "--version"]))
   self.assertIsNone(m._module_launch_fallback([str(py), "-m", "graphify", "--version"]))
   def run_first_bad(argv, **_kw):
    if argv[0] == str(exe):
     err = OSError("blocked"); err.winerror = 4551; raise err
    if argv[0] == str(cmd):
     return subprocess.CompletedProcess(argv, 1, stdout="", stderr="bad cmd")
    return subprocess.CompletedProcess(argv, 0, stdout="graphify 0.1\n", stderr="")
   probed2 = m.probe_account_dependency("graphify", str(exe), {"probe": ["graphify", "--version"]}, runner=run_first_bad)
   self.assertTrue(probed2["healthy"])
   self.assertEqual([str(py), "-m", "graphify"], probed2["launcherFallback"])
   spec = {"schemaVersion": 3, "dependencies": {"graphify": {"executables": ["graphify"], "probe": ["graphify", "--version"]}}}
   bad_fb = {"healthy": False, "version": None, "detail": "exit-1", "launcherFallback": [str(cmd)]}
   with mock.patch.object(m, "load_greenlit_commands", return_value={}), \
     mock.patch.object(m, "publish_user_tool_paths"), \
     mock.patch.object(m, "_which_account_command", return_value=str(exe)), \
     mock.patch.object(m, "probe_account_dependency", return_value=bad_fb):
    comps, cmds = m.discover_account_commands(spec)
   self.assertEqual(str(exe.resolve()), cmds["graphify"])
   self.assertEqual(str(exe.resolve()), comps["graphify"]["executable"])
   self.assertEqual(str(exe.resolve()), comps["graphify"]["siblings"]["graphify"])
   _wt(cmd, "@echo off\r\nexit /b 1\r\n")
   ok_fb = {"healthy": True, "version": "0.1", "detail": "passed", "launcherFallback": [str(py), "-m", "graphify"]}
   with mock.patch.object(m, "load_greenlit_commands", return_value={}), \
     mock.patch.object(m, "publish_user_tool_paths"), \
     mock.patch.object(m, "_which_account_command", return_value=str(exe)), \
     mock.patch.object(m, "probe_account_dependency", return_value=ok_fb):
    comps2, cmds2 = m.discover_account_commands(spec)
   self.assertEqual(str(cmd.resolve()), cmds2["graphify"])
   self.assertIn("-m graphify", _rt(cmd))
   self.assertNotIn("exit /b 1", _rt(cmd))
 def test_1384_py_regex_resolve_and_sac_guards(self):
  m, po, M = self.module, mock.patch.object, mock.Mock
  for bad in ("/x/python.sh", "/x/python.py", "/x/notpython"):
   self.assertEqual([bad], m._store_command_prefix("graphify", bad))
   self.assertIsNone(m._graphify_setup_parts([bad, "-m", "graphify", "extract", "."]))
  self.assertIsNone(m.mempalace_project_setup_action(["notpython", "-m", "mempalace", "init", "."]))
  self.assertIsNone(m.mempalace_project_setup_action(["/x/python.sh", "-m", "mempalace", "init", "."]))
  self.assertEqual("init", m.mempalace_project_setup_action(["C:\\python3.12.exe", "-m", "mempalace", "init", "."]))
  with _TD() as td:
   d = Path(td); exe, cmd, py = d / "graphify.exe", d / "graphify.cmd", d / "python.exe"
   exe.write_bytes(b""); py.write_bytes(b""); _wt(cmd, "@echo off\r\n")
   spec = {"schemaVersion": 3, "dependencies": {"graphify": {"executables": ["graphify"], "probe": ["graphify", "--version"]}}}
   with mock.patch.multiple(m, load_greenlit_commands=M(return_value={}), publish_user_tool_paths=mock.DEFAULT, _which_account_command=M(return_value=str(exe)), probe_account_dependency=M(return_value={"healthy": True, "version": "0.1", "detail": "ok", "launcherFallback": [str(cmd)]})):
    self.assertEqual(str(cmd.resolve()), m.discover_account_commands(spec)[1]["graphify"])
   loc = {"graphify": {"healthy": False, "classification": "code-integrity-blocked", "sacFallbackExhausted": True, "executable": str(exe)}, "memory": {"healthy": False, "classification": "code-integrity-blocked", "sacFallbackExhausted": True, "executable": str(d / "memory.cmd")}}
   with po(m, "_signed_module_python", return_value=str(py)) as sp, po(m, "write_optional_store_cmd_shim") as ws:
    self.assertEqual([], m.release_optional_store_blocks(loc, ["graphify", "memory"]))
   self.assertEqual(str(py), loc["graphify"]["python"]); ws.assert_called_once_with(str(exe), str(py)); sp.assert_called_once_with("graphify", str(exe)); self.assertNotIn("python", loc["memory"])
   uv, err, sc, sp_py = str(d / "uv.exe"), m._AccountCommandError("blocked", stderr="os error 4551", stdout=""), [], str(d / "signed-py.exe")
   l2, c2 = {"graphify": {"executable": str(exe)}}, {"uv": uv, "npm": "npm", "graphify": str(exe)}
   with mock.patch.multiple(m, validate_runtime_specification=mock.DEFAULT, read_account_receipt=M(side_effect=ValueError), discover_account_commands=M(side_effect=[(l2, c2), (l2, c2)]), resolve_account_actions=M(return_value={"graphify": {"action": "installed"}}), _ensure_account_prerequisites=M(return_value=(l2, c2)), _resolve_account_python=M(return_value=(str(py), "Valid", "only-system")), _signed_module_python=M(return_value=sp_py), account_tool_plan=M(return_value={"graphify": [[uv, "tool", "install", "graphifyy"]]}), run_uv_tool_install_with_lock=M(side_effect=err), write_optional_store_cmd_shim=M(side_effect=lambda a, b: sc.append((a, b)) or str(cmd)), release_optional_store_blocks=M(return_value=[]), _run_account_mempalace_setup=mock.DEFAULT, select_account_receipt_components=M(return_value={}), write_account_receipt=M(return_value={})):
    m.install_account_dependencies(d, spec, allow_root=True)
   self.assertEqual([(str(exe), sp_py)], sc); self.assertEqual(sp_py, l2["graphify"]["python"])
 def test_1387_python3_cmd_regex_and_venv_symlink_preservation(self):
  m, M = self.module, mock.Mock
  from runtime import stores
  for shim in ("C:\\bin\\python3.cmd", "C:\\bin\\python3.12.cmd", "C:\\bin\\python.bat"):
   self.assertEqual([shim, "-m", "graphify"], m._store_command_prefix("graphify", shim))
   self.assertEqual("init", m.mempalace_project_setup_action([shim, "-m", "mempalace", "init", "."]))
   self.assertEqual(([shim, "-m", "graphify"], "extract"), m._graphify_setup_parts([shim, "-m", "graphify", "extract", "."]))
   with mock.patch("runtime.dependencies.resolve_greenlit_command", return_value=shim):
    self.assertIsNone(stores._recorded_tool("graphify"))
  if os.name != "nt" and hasattr(os, "symlink"):
   with _TD() as td:
    base = Path(td)
    real_py = base / "sys" / "python3.14"; real_py.parent.mkdir(); real_py.write_text("#!/bin/sh\n")
    venv = base / "venv"; (venv / "bin").mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("home = /usr/bin\n")
    venv_py = venv / "bin" / "python"; venv_py.symlink_to(real_py)
    exe = base / "tool.exe"; exe.write_bytes(b"")
    cmd = base / "tool.cmd"; _wt(cmd, "@echo off\r\n")
    spec = {"schemaVersion": 3, "dependencies": {"graphify": {"executables": ["graphify"], "probe": ["graphify", "--version"]}}}
    with mock.patch.multiple(m, load_greenlit_commands=M(return_value={}), publish_user_tool_paths=mock.DEFAULT, _which_account_command=M(return_value=str(exe)), probe_account_dependency=M(return_value={"healthy": True, "version": "0.1", "detail": "ok", "launcherFallback": [str(venv_py)]})):
     chosen = m.discover_account_commands(spec)[1]["graphify"]
    self.assertEqual(str(venv_py.parent.resolve() / venv_py.name), chosen)
    self.assertNotEqual(str(real_py.resolve()), chosen)
    with mock.patch.multiple(m, load_greenlit_commands=M(return_value={}), publish_user_tool_paths=mock.DEFAULT, _which_account_command=M(return_value=str(exe)), probe_account_dependency=M(return_value={"healthy": True, "version": "0.1", "detail": "ok", "launcherFallback": [str(cmd)]})):
     self.assertEqual(str(cmd.resolve()), m.discover_account_commands(spec)[1]["graphify"])
if __name__ == "__main__":
 unittest.main()
