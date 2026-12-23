"""Portable ChaosEngine host adapter tests (#4795)."""
from __future__ import annotations
import contextlib, errno, hashlib, json, os, re, shutil, sqlite3, sys, tempfile, threading, time, unittest
import subprocess  # nosec B404 - fixed Git acceptance commands.
import unittest.mock as mock
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path: sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))  # noqa: E402,E702 - self-locating under python3 -I (#7197)
from runtime.repo_layout import harness_root, hooks_root, manifest_path, runtime_root, tool_entry, vendor_root, skills_root  # noqa: E402
from tests.scripts.ce_installed_fixture import load_unregistered  # noqa: E402
from tests.scripts.overlay_in_temp import lazy_session_overlay  # noqa: E402
from tests.support.io_helpers import _TD, _TDP, _mk, _rt, _wt  # noqa: E402
OVERLAY, HOSTS, TOOL = lazy_session_overlay(ROOT), runtime_root(ROOT) / "hosts.py", tool_entry(ROOT)
_COPILOT_HOOK_EVENTS = {"sessionStart", "sessionEnd", "userPromptSubmitted", "userPromptTransformed", "preToolUse", "postToolUse", "postToolUseFailure", "permissionRequest", "agentStop", "subagentStart", "subagentStop", "preCompact", "errorOccurred", "notification"}
_GROK_EVENTS = ("session_start", "subagent_start", "user_prompt_submit", "pre_tool_use", "post_tool_use", "post_tool_use_failure", "stop", "subagent_stop", "session_end")
_MAVEN_COMMIT = "4475ff6c61f23ea9a93cb6d5665a63235ef2ef36"
_CE, _TP, _SK, _MD, _SQ = ".chaos-engine", ".chaos-engine/tool.py", ".chaos-engine/skills/chaos-engine/SKILL.md", ".chaos-engine-state/mempalace", "sqlite_exact.sqlite3"
_MM, _MP, _MV, _MKT = "chaosengine-memory", "chaosengine-mempalace", "maven-tools-mcp", "ChaosEngine/client-marketplaces"
_AG, _CL, _GH, _GM = ".agents/skills/chaos-engine/SKILL.md", ".claude/skills/chaos-engine/SKILL.md", ".github/skills/chaos-engine/SKILL.md", ".gemini/skills/chaos-engine/SKILL.md"
_MCP, _GSET, _CTOML, _HG, _HD = ".mcp.json", ".gemini/settings.json", ".codex/config.toml", "plugins/chaos-engine/hooks/guard.py", ".chaos-engine/hooks"
_TX, _WT, _PRE, _POST, _HEN = ".chaos-engine.transaction.json", "CHAOS_ENGINE_GUARD_WAIT_MS", "PreToolUse", "PostToolUse", "hook_event_name"
_H, _ST, _RR, _CMD, _U8, _DT, _MSV, _HKS = "healthy", "status", "recovery-required", "command", "utf-8", "detail", "mcpServers", "hooks"
_CW, _AW, _MKL, _MKR, _MKA, _PLL = "commandWindows", "argsWindows", "marketplace list", "marketplace remove", "marketplace add", "plugin list"
_PLA, _PLR, _MJ, _T1, _T2 = "plugin add", "plugin remove", "marketplace root does not contain a supported manifest", "1" * 40, "2" * 40
_MKE = "Error: failed to load marketplace(s):"
_SH_EV = json.dumps({_HEN: _PRE, "tool_name": "Bash"})
_CE4 = ("chaos-engine", "caveman", "ponytail", "icm-architect")
_PM2 = ("chaosengine-memory", "chaosengine-mempalace")
def _mt_st(m, r): return m.maven_tools_cache_status(root=r)[_ST]
def _ms(m, p): return m.mempalace_runtime_status(p)[_ST]
def _ce(t): return _consumer(t, "# ChaosEngine\n", _U8)
def _out(c): return c.stdout + c.stderr
def _imp(m, p): return m.initialize_mempalace_runtime(p)
def _inst1(m, p): return m.install(p, core_commit=_T1)
def _none_map(m): return {k: None for k in m.managed_paths()}
def _hosts(): return load_unregistered("chaos_engine_hosts", HOSTS)
def _tool(): return load_unregistered("chaos_engine_tool", TOOL)
def _rj(p: Path): return json.loads(_rt(p))
def _wj(p: Path, obj, **kw): return _wt(p, json.dumps(obj, **kw))
def _mk_wt(p: Path, text: str) -> Path: _mk(p.parent); _wt(p, text); return p
def _mock_json(v, rc: int = 0, err: str = ""): return mock.Mock(returncode=rc, stdout=json.dumps(v), stderr=err)
def _cp_json(p, rc: int = 0): return subprocess.CompletedProcess([], rc, json.dumps(p), "")
def _rpc_ok() -> mock.Mock: return mock.Mock(returncode=0, stdout="\n".join(json.dumps({"jsonrpc": "2.0", "id": i, "result": r}) for i, r in ((1, {}), (2, {"tools": []}))) + "\n")
def _write_receipt(m, p: Path, r: dict) -> None: p.joinpath(m.RECEIPT_NAME).write_bytes(m.receipt_bytes(r, p))
def _up(m, b, a, c): return m.upgrade_before_images(Path("."), b, a, c)
def _git(*args, **kw): return subprocess.run(["git", *args], **kw)  # nosec B603 B607 - fixed git argv on temp fixture.
def _bash(cmd, cwd, inp, env): return subprocess.run(["bash", "-c", cmd], cwd=cwd, input=inp, capture_output=True, env=env, check=False)  # nosec B603 B607
def _w_tool(p: Path): _mk_wt(p / _TP, "# owned\n")
def _stg(tmp, m, name="staging-unique"):
  s = Path(tmp) / name
  return s, _jar_receipt(s / f"{_MV}-{m.MAVEN_TOOLS_MCP_VERSION}.jar", m.MAVEN_TOOLS_MCP_VERSION, m.MAVEN_TOOLS_MCP_COMMIT, name=m.MAVEN_TOOLS_MCP_RECEIPT)
def _jar_receipt(jar: Path, version: str = "3.2.0", commit: str = _MAVEN_COMMIT, *, name: str = "install-receipt.json", sha: str | None = None, data: bytes = b"jar") -> Path:
  _mk(jar.parent); jar.write_bytes(data)
  _wj(jar.with_name(name), {"version": version, "commit": commit, "jar": jar.name, "sha256": sha if sha is not None else hashlib.sha256(data).hexdigest()})
  return jar
def _maven_cache(m, base: Path, *, sha: str | None = None, data: bytes = b"jar") -> tuple[Path, Path, Path]:
  ver = base / m.MAVEN_TOOLS_MCP_VERSION
  return base, ver, _jar_receipt(ver / f"{_MV}-{m.MAVEN_TOOLS_MCP_VERSION}.jar", m.MAVEN_TOOLS_MCP_VERSION, m.MAVEN_TOOLS_MCP_COMMIT, name=m.MAVEN_TOOLS_MCP_RECEIPT, sha=sha, data=data)
def _plugin_manifest(project: Path, name: str = "chaos-engine", version: str = "1.0.7") -> Path:
  return _mk_wt(project / f"plugins/{name}/.codex-plugin/plugin.json", json.dumps({"name": name, "version": version}))
def _fake_codex_runner(m, project: Path, root: Path, mkt: str, state: dict, calls: list | None = None, *, remove_check=None, list_err=None):
  def runner(command, **_options):
    if calls is not None: calls.append(list(command))
    joined = " ".join(command[1:])
    if _MKL in joined:
      if list_err is not None and (err := list_err()) is not None: return err
      value = {"marketplaces": [{"name": mkt, "root": str(root)}] if state["marketplace"] else []}
    elif _MKR in joined:
      remove_check(command) if remove_check else state.__setitem__("marketplace", False); value = {}
    elif _MKA in joined: state["marketplace"] = True; value = {}
    elif _PLL in joined:
      cs = m.activation_plugins(project, mkt)
      value = {"installed": [{"pluginId": cs[n]["id"], "version": cs[n]["version"], "installed": True, "enabled": True, "source": {"path": str(root / f"plugins/{n}")}} for n in state["plugins"]], "available": []}
    elif _PLA in joined: state["plugins"].add(next(i for i in command if "@" in i).split("@", 1)[0]); value = {}
    else: raise AssertionError(command)
    return _mock_json(value)
  return runner
def _consumer(tmp: str, text: str = '# C\n', enc: str = _U8) -> Path:
  p = Path(tmp) / 'consumer'; s = p / _SK; s.parent.mkdir(parents=True); s.write_text(text, encoding=enc); return p
class _TmpConsumer:
  def __init__(self, text: str = '# C\n', enc: str = _U8): self._t, self._text, self._enc = _TD(), text, enc
  def __enter__(self) -> Path:
    root = self._t.__enter__()
    try: return _consumer(root, self._text, self._enc)
    except BaseException: self._t.__exit__(*sys.exc_info()); raise
  def __exit__(self, *exc): return self._t.__exit__(*exc)
def create_sqlite_exact_state(path: Path) -> None:
  db = sqlite3.connect(path)
  try:
    db.executescript("PRAGMA journal_mode=WAL;CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);CREATE TABLE collections(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL UNIQUE,dimension INTEGER,created_at TEXT NOT NULL);CREATE TABLE documents(collection_id INTEGER NOT NULL,id TEXT NOT NULL,document TEXT NOT NULL,metadata_json TEXT NOT NULL,embedding BLOB NOT NULL,dim INTEGER NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,PRIMARY KEY(collection_id,id),FOREIGN KEY(collection_id) REFERENCES collections(id) ON DELETE CASCADE);CREATE INDEX idx_documents_collection ON documents(collection_id);INSERT INTO collections(name,created_at) VALUES('mempalace_drawers','2026-08-15T00:00:00Z');")
    db.commit()
  finally: db.close()
def create_chroma_state(path: Path) -> None:
  db = sqlite3.connect(path)
  try:
    db.executescript("CREATE TABLE collections(id TEXT PRIMARY KEY,name TEXT NOT NULL,dimension INTEGER,database_id TEXT NOT NULL,config_json_str TEXT,schema_str TEXT);CREATE TABLE segments(id TEXT PRIMARY KEY,type TEXT NOT NULL,scope TEXT NOT NULL,collection TEXT NOT NULL);CREATE TABLE embeddings_queue(seq_id INTEGER PRIMARY KEY,created_at TIMESTAMP NOT NULL,operation INTEGER NOT NULL,topic TEXT NOT NULL,id TEXT NOT NULL,vector BLOB,encoding TEXT,metadata TEXT);")
    db.commit()
  finally: db.close()
_WITH_MCP = None
def setUpModule():
  global _WITH_MCP
  _WITH_MCP = mock.patch.dict(os.environ, {"CHAOS_ENGINE_WITH_MCP": "1"})
  _WITH_MCP.start()
def tearDownModule():
  if _WITH_MCP is not None: _WITH_MCP.stop()
class ChaosEngineHostsTest(unittest.TestCase):
  def test_hook_receipt_reports_exact_hash_trust_and_restart_only_on_change(self):
    m = _hosts()
    with _TD() as t:
      p = _ce(t); first = _inst1(m, p)
      self.assertTrue(first["restartRequired"])
      self.assertEqual("review-required", first["hookTrust"])
      self.assertTrue(first["changedHooks"])
      self.assertEqual(set(first["hookHashes"]), set(first["changedHooks"]))
      for digest in first["hookHashes"].values(): self.assertRegex(digest, r"^[0-9a-f]{64}$")
      second = _inst1(m, p)
      self.assertFalse(second["restartRequired"])
      self.assertEqual([], second["changedHooks"])
      self.assertEqual(first["hookHashes"], second["hookHashes"])
      st = m.verify(p)
      self.assertEqual("review-required", st["hookTrust"])
      self.assertFalse(st["restartRequired"])
      self.assertEqual(second["hookHashes"], st["hookHashes"])
  def test_grok_runtime_requires_trust_and_complete_loaded_lifecycle(self):
    m = _hosts()
    healthy = {"projectTrusted": True, _HKS: [{"event": e, "target": "python3 .chaos-engine/hooks/guard.py"} for e in _GROK_EVENTS]}
    with _TDP() as p:
      for payload, exp in ((healthy, _H), ({**healthy, "projectTrusted": False}, "sync-advisory"), ({**healthy, _HKS: healthy[_HKS][:-1]}, "sync-advisory")):
        calls = []
        st = m.grok_runtime_status(p, executable="grok", runner=lambda c, **kw: calls.append((c, kw)) or _cp_json(payload))
        self.assertEqual(exp, st[_ST])
        self.assertEqual(["grok", "inspect", "--json"], calls[0][0])
        self.assertNotIn("--trust", calls[0][0])
        if payload.get("projectTrusted") is not True: self.assertIn("/hooks-trust", st[_DT])
        elif exp == "sync-advisory": self.assertNotIn("/hooks-trust", st[_DT])
      failed = m.grok_runtime_status(p, executable="grok", runner=lambda *_a, **_k: _cp_json({}, 1))
      self.assertEqual("failed", failed[_ST])
      self.assertEqual("CE_GROK_INSPECT_FAILED", failed["code"])
      self.assertIs(False, failed["hooksLoaded"])
      self.assertNotIn("/hooks-trust", failed[_DT])
  def test_grok_runtime_treats_launch_py_hooks_as_loaded_when_trusted(self):
    """#8102/#1211: current hook commands delegate via run.sh (<=300 chars), not guard.py."""
    m = _hosts(); cmd = m.chaos_guard_locator_command(windows=False, host="grok")
    self.assertNotIn("guard.py", cmd); self.assertIn("hooks/run.sh", cmd)
    self.assertLessEqual(len(cmd), m.HOOK_COMMAND_MAX_CHARS)
    healthy = {"projectTrusted": True, _HKS: [{"event": e, "target": cmd} for e in _GROK_EVENTS]}
    with _TDP() as p:
      st = m.grok_runtime_status(p, executable="grok", runner=lambda _c, **_k: _cp_json(healthy))
      self.assertEqual(_H, st[_ST]); self.assertNotIn("/hooks-trust", str(st.get(_DT) or ""))
      for dropped in _GROK_EVENTS:
        kept = [h for h in healthy[_HKS] if h["event"] != dropped]
        inc = m.grok_runtime_status(p, executable="grok", runner=lambda _c, kept=kept, **_k: _cp_json({**healthy, _HKS: kept}))
        self.assertEqual("sync-advisory", inc[_ST], dropped)
        self.assertIn(dropped, inc[_DT])
        self.assertNotIn("/hooks-trust", inc[_DT])
  def test_grok_unbound_root_reports_pretool_hook_and_missing_rules(self):
    m = _hosts()
    with _TDP() as p:
      loaded = {"projectRoot": None, "projectTrusted": False, _HKS: [{"event": _PRE, "target": "python3 .chaos-engine/hooks/launch.py grok"}], "rules": [".grok/rules/other.md"]}
      st = m.grok_runtime_status(p, executable="grok", runner=lambda *_a, **_k: _cp_json(loaded))
      self.assertEqual("failed", st[_ST])
      self.assertEqual("CE_GROK_PROJECT_UNBOUND", st["code"])
      self.assertIs(True, st["hooksLoaded"])
      self.assertNotIn("/hooks-trust", st[_DT])
      self.assertIn("rules were not loaded", st[_DT])
      listed = m.grok_runtime_status(p, executable="grok", runner=lambda *_a, **_k: _cp_json({**loaded, "rules": ["AGENTS.md"]}))
      self.assertIs(True, listed["hooksLoaded"])
      self.assertNotIn("rules were not loaded", listed[_DT])
      self.assertNotIn("/hooks-trust", listed[_DT])
  def test_grok_user_hook_merges_pretooluse_under_temp_home(self):
    m = _hosts()
    with _TD() as t:
      home = Path(t); proj = home / "workspace"; ld = proj / _HD; ld.mkdir(parents=True)
      shutil.copy(hooks_root(ROOT) / "launch.py", ld / "launch.py")
      bare = home / "bare"; bare.mkdir()
      with mock.patch.dict(os.environ, {}, clear=False):
        os.environ.pop("GROK_HOME", None)
        missing = m.sync_grok_user_hooks(bare, home=home / "no-launch")
        created = m.sync_grok_user_hooks(proj, home=home)
        again = m.sync_grok_user_hooks(proj, home=home)
      self.assertEqual("skipped", missing[_ST])
      self.assertEqual("launch-missing", missing[_DT])
      self.assertFalse((home / "no-launch" / ".grok/hooks/chaos-engine.json").exists())
      path = home / ".grok/hooks/chaos-engine.json"
      self.assertEqual(_H, created[_ST]); self.assertEqual(str(path), created["path"])
      self.assertTrue(created["changed"]); self.assertFalse(again["changed"])
      doc = _rj(path)
      self.assertEqual({_PRE}, set(doc[_HKS]))
      cmd = doc[_HKS][_PRE][0][_HKS][0][_CMD]
      self.assertIn("--layer", cmd); self.assertIn("user", cmd); self.assertIn(_PRE, cmd); self.assertNotIn("exit 2", cmd)
      outside = home / "outside"; outside.mkdir()
      env = os.environ.copy()
      for k in ("CHAOS_ENGINE_USER_PAYLOAD", "GROK_HOOK_EVENT", "CLAUDE_CODE_ENTRYPOINT", "CURSOR_TRACE_ID"): env.pop(k, None)
      missed = _bash(cmd, outside, b"{}", env)
      self.assertEqual(0, missed.returncode, missed.stderr.decode(errors="replace")); self.assertNotIn(b"block", missed.stdout)
      bound = home / "bound"; gd = bound / _HD; gd.mkdir(parents=True)
      for _hname in ("launch.py", "run.sh", "run.ps1", "run.py"):
        shutil.copy(hooks_root(ROOT) / _hname, gd / _hname)
      _wt(bound / _CE / "install.py", "print('project')\n")
      log = bound / "guard-log"
      _wt(gd / "guard.py", f"import json, sys\nfrom pathlib import Path\ntry:\n event = json.loads(sys.stdin.read() or '{{}}').get('hook_event_name') or ''\nexcept ValueError:\n event = ''\nPath({str(log)!r}).open('a', encoding='utf-8').write(event + '\\n')\nprint('{{\"decision\": \"allow\"}}')\n")
      ran = _bash(cmd, bound, b"{}", env)
      self.assertEqual(0, ran.returncode, ran.stderr.decode(errors="replace")); self.assertFalse(log.is_file())
      pdoc = json.loads(m.lifecycle_hooks_document("grok").decode())
      scmd, pcmd = pdoc[_HKS]["SessionStart"][0][_HKS][0][_CMD], pdoc[_HKS][_PRE][0][_HKS][0][_CMD]
      self.assertIn(" SessionStart", scmd); self.assertNotIn(" SessionStart", pcmd)
      payload = json.dumps({"session_id": "sess-276", "cwd": str(bound)}).encode()
      started = _bash(scmd, bound, payload, env)
      layer = bound / ".chaos-engine-state/sessions/sess-276.layer"
      self.assertEqual(0, started.returncode, started.stderr.decode(errors="replace"))
      self.assertTrue(layer.is_file()); self.assertEqual("project\n", _rt(layer))
      _wt(log, "")
      ppre = _bash(pcmd, bound, json.dumps({"session_id": "sess-276", _HEN: _PRE, "cwd": str(bound)}).encode(), env)
      self.assertEqual(0, ppre.returncode, ppre.stderr.decode(errors="replace")); self.assertEqual([_PRE], _rt(log).splitlines())
      deferred = _bash(cmd, bound, payload, env)
      self.assertEqual(0, deferred.returncode, deferred.stderr.decode(errors="replace")); self.assertEqual([_PRE], _rt(log).splitlines())
      _wj(path, {_HKS: {"SessionStart": [{_HKS: [{"type": _CMD, _CMD: "user-hook"}]}], _PRE: doc[_HKS][_PRE]}})
      with mock.patch.dict(os.environ, {}, clear=False):
        os.environ.pop("GROK_HOME", None); mst = m.sync_grok_user_hooks(proj, home=home)
      merged = _rj(path)
      self.assertEqual("user-hook", merged[_HKS]["SessionStart"][0][_HKS][0][_CMD])
      self.assertIn(_PRE, merged[_HKS]); self.assertEqual(1, len(merged[_HKS][_PRE])); self.assertEqual(_H, mst[_ST])
      gh = home / "grok-home"
      with mock.patch.dict(os.environ, {"GROK_HOME": str(gh)}): est = m.sync_grok_user_hooks(proj, home=home / "ignored")
      self.assertEqual(str(gh / "hooks/chaos-engine.json"), est["path"])
      self.assertEqual({_PRE}, set(_rj(gh / "hooks/chaos-engine.json")[_HKS]))
  def test_grok_user_plugin_skips_when_manifest_missing(self):
    m = _hosts()
    with _TDP() as p:
      _mk_wt(p / "plugins/chaos-engine/.codex-plugin/plugin.json", "{}\n")
      calls = []
      st = m.sync_grok_user_plugin(p, home=p / "home", executable="/usr/bin/grok", runner=lambda c, **_k: (calls.append(c), subprocess.CompletedProcess(c, 0, "", ""))[1])
      self.assertEqual({_ST: "skipped", _DT: "plugin-missing", "path": str(p / "agent-plugins/chaos-engine")}, st)
      self.assertEqual([], calls)
  def test_codex_hook_file_is_configured_not_active(self):
    """#8103: a generated hooks.json is not evidence the hook ran."""
    m = _hosts(); doc = json.loads(m.lifecycle_hooks_document("codex"))
    with _TD() as t:
      p = Path(t); _mk_wt(p / ".codex/hooks.json", json.dumps(doc))
      cfg = m.codex_hook_status(p)
      self.assertEqual("configured", cfg[_ST]); self.assertIn("/hooks", cfg[_DT]); self.assertNotIn("activated", cfg[_ST])
      d = m.codex_hook_status(p, config_texts=("[features]\nhooks = false\n",))
      self.assertEqual("disabled", d[_ST]); self.assertIn("hooks = true", d[_DT])
      a = m.codex_hook_status(p, config_texts=("[features]\ncodex_hooks = false\n",))
      self.assertEqual("disabled", a[_ST]); self.assertIn("hooks = true", a[_DT])
      _wt(p / ".codex/hooks.json", "{")
      u = m.codex_hook_status(p)
      self.assertEqual("unsupported", u[_ST]); self.assertIn("not valid JSON", u[_DT])
      self.assertEqual("absent", m.codex_hook_status(Path(t) / "empty")[_ST])
  def test_codex_registers_permission_model_and_interrupt(self):
    """#275: one Codex hook file gains the four official events."""
    m = _hosts(); hooks = json.loads(m.lifecycle_hooks_document("codex"))[_HKS]
    expected = {"SessionStart", "SubagentStart", "UserPromptSubmit", _PRE, _POST, "Stop", "SubagentStop", "PreCompact", "PostCompact", "SessionEnd", "PermissionRequest", "PreModelRequest", "PostModelRequest", "Interrupt"}
    self.assertEqual(expected, set(hooks))
    self.assertNotIn("PostToolUseFailure", hooks)
    self.assertEqual(3, hooks["Interrupt"][0][_HKS][0]["timeout"])
    self.assertNotIn("matcher", hooks["PermissionRequest"][0])
    self.assertNotIn("matcher", hooks["Interrupt"][0])
    self.assertEqual("https://learn.chatgpt.com/docs/hooks", m._CODEX_HOOKS_DOC)
  def test_detected_client_plugins_are_registered_installed_and_verified(self):
    m = _hosts()
    with _TD() as t:
      p = _ce(t); _inst1(m, p)
      aroot, mkt, _pid, _ver = m.activation_contract(p)
      state = {"codex_marketplace": False, "codex_plugins": set(), "claude_marketplace": False, "claude_plugins": set()}
      calls = []
      def runner(cmd, **opts):
        calls.append((cmd, opts.get("cwd")))
        c = Path(cmd[0]).stem; j = " ".join(cmd[1:]); mk, pk = f"{c}_marketplace", f"{c}_plugins"
        if _MKL in j: v = {"marketplaces": [{"name": mkt, "root": str(aroot)}] if state[mk] else []} if c == "codex" else ([{"name": mkt, "path": str(aroot)}] if state[mk] else [])
        elif _MKA in j: state[mk] = True; v = {}
        elif _MKR in j: state[mk] = False; v = {}
        elif _PLL in j:
          recs = []
          for n in state[pk]:
            ct = m.activation_plugins(p, mkt)[n]
            recs.append({"pluginId": ct["id"], "version": ct["version"], "installed": True, "enabled": True, "source": {"path": str(aroot / f"plugins/{n}")}} if c == "codex" else {"id": ct["id"], "version": ct["version"], "enabled": True, "projectPath": str(p), "installPath": str(aroot / f"plugins/{n}")})
          v = {"installed": recs, "available": []}
        elif _PLA in j or "plugin install" in j: state[pk].add(next(i for i in cmd if "@" in i).split("@", 1)[0]); v = {}
        elif _PLR in j or "plugin uninstall" in j: state[pk].discard(next(i for i in cmd if "@" in i).split("@", 1)[0]); v = {}
        else: raise AssertionError(cmd)
        return _mock_json(v)
      rcpt = m.activate_detected_plugins(p, runner=runner, which=lambda n: n)
      st = m.detected_plugin_status(p, runner=runner, which=lambda n: n)
      self.assertEqual({f"{c}:{n}" for c in ("codex", "claude") for n in _CE4}, set(rcpt["createdPlugins"]))
      self.assertNotIn("cavemanProxy", rcpt)
      self.assertFalse(any(c and c[0] in {"npm", "caveman"} for c, _ in calls))
      self.assertTrue(all(i[_ST] == _H for i in st.values()))
      self.assertTrue(all(cwd == p for _, cwd in calls))
      m.uninstall(p, runner=runner, which=lambda n: n)
      self.assertFalse(any(state.values())); self.assertFalse(aroot.exists())
  def test_restore_client_activation_uses_snapshot_plugin_set(self):
    m = _hosts()
    with _TD() as t:
      p = _ce(t); _inst1(m, p); root, mkt, _, _ = m.prepare_activation_bundle(p)
      for n in _CE4[1:]: shutil.rmtree(root / f"plugins/{n}")
      act = {"marketplaceName": mkt, "bundleRoot": str(root), "ownedClients": ["codex"], "pluginVersion": "1.0.0", "claudeLocalBefore": None}
      calls = []
      m.restore_client_activation(p, act, runner=lambda c, **_k: (calls.append(c), _mock_json({}))[1], which=lambda n: n if n == "codex" else None)
      self.assertIn(["plugin", "marketplace", "add", str(root), "--json"], [c[1:] for c in calls if c[0] == "codex"])
      self.assertIn(["plugin", "add", f"{m.PLUGIN_NAME}@{mkt}", "--json"], [c[1:] for c in calls if c[0] == "codex"])
      joined = " ".join(" ".join(c) for c in calls if c[0] == "codex")
      self.assertNotIn("caveman", joined); self.assertNotIn("ponytail", joined); self.assertNotIn("icm-architect", joined)
  def test_activation_marketplace_identity_is_collision_safe_across_projects(self):
    m = _hosts()
    with _TD() as t:
      a, b = Path(t) / "first", Path(t) / "second"
      for p in (a, b): _plugin_manifest(p)
      self.assertNotEqual(m.activation_contract(a)[1], m.activation_contract(b)[1])
  def test_activation_bundle_uses_durable_user_data_root(self):
    m = _hosts()
    with _TD() as t:
      p = Path(t) / "consumer"; _plugin_manifest(p); dr = Path(t) / "user-data"
      with mock.patch.dict(m.os.environ, {"XDG_DATA_HOME": str(dr)}): root, mkt, _, _ = m.activation_contract(p)
      self.assertEqual(dr / _MKT / mkt, root); self.assertNotIn(".chaos-engine-state", str(root))
  def test_activation_removes_only_proven_stale_owned_marketplace(self):
    m = _hosts()
    with _TD() as t:
      p = _ce(t); _inst1(m, p); root, mkt, _, _ = m.activation_contract(p)
      sr = p / ".chaos-engine-state/client-marketplace"; state = {"stale": True, "marketplace": False, "plugins": set()}; calls = []
      err = lambda: mock.Mock(returncode=1, stdout="", stderr=f"{_MKE} - `{mkt}` at {sr} {_MJ}") if state["stale"] else None
      runner = _fake_codex_runner(m, p, root, mkt, state, calls, remove_check=lambda _c: state.__setitem__("stale", False), list_err=err)
      rcpt = m.activate_detected_plugins(p, runner=runner, which=lambda n: n if n == "codex" else None)
      self.assertEqual(_H, rcpt["clients"]["codex"][_ST])
      self.assertEqual(1, sum(c[1:] == ["plugin", "marketplace", "remove", mkt] for c in calls))
  def test_stale_owned_marketplaces_extracts_all_ce_owned_from_multi_error(self):
    m = _hosts()
    with _TD() as t:
      dr = Path(t) / "user-data"; first, second, foreign = "chaos-engine-" + ("a" * 12), "chaos-engine-" + ("b" * 12), "foreign-marketplace"
      fr, sr, fnr = dr / _MKT / first, dr / _MKT / second, dr / "other" / foreign
      for d in (fr, sr, fnr): d.mkdir(parents=True)
      err = RuntimeError(f"client plugin command failed: {_MKE}\n- `{first}` at {fr}: {_MJ}\n- `{foreign}` at {fnr}: {_MJ}\n- `{second}` at {sr} {_MJ}\n")
      self.assertEqual([first, second], m.stale_owned_marketplaces(err)); self.assertEqual(first, m.stale_owned_marketplace(err))
  def test_activation_prunes_all_stale_owned_marketplaces_from_multi_error(self):
    m = _hosts()
    with _TD() as t:
      p = _ce(t); dr = Path(t) / "user-data"
      with mock.patch.dict(m.os.environ, {"XDG_DATA_HOME": str(dr)}): _inst1(m, p); root, mkt, _, _ = m.activation_contract(p)
      stales = {"chaos-engine-" + ("a" * 12), "chaos-engine-" + ("b" * 12)}
      state = {"stale": set(stales), "marketplace": False, "plugins": set()}; calls = []
      def _err():
        if not state["stale"]: return None
        return mock.Mock(returncode=1, stdout="", stderr=f"{_MKE}\n" + "\n".join(f"- `{n}` at {dr / _MKT / n}: {_MJ}" for n in sorted(state["stale"])))
      def _rm(cmd):
        rm = cmd[cmd.index("remove") + 1]
        self.assertIn(rm, stales); self.assertNotEqual(rm, "foreign-marketplace"); state["stale"].discard(rm)
      runner = _fake_codex_runner(m, p, root, mkt, state, calls, remove_check=_rm, list_err=_err)
      with mock.patch.dict(m.os.environ, {"XDG_DATA_HOME": str(dr)}): rcpt = m.activate_detected_plugins(p, runner=runner, which=lambda n: n if n == "codex" else None)
      self.assertEqual(_H, rcpt["clients"]["codex"][_ST])
      removed = [c[c.index("remove") + 1] for c in calls if _MKR in " ".join(c[1:])]
      self.assertEqual(stales, set(removed)); self.assertEqual(2, len(removed)); self.assertFalse(state["stale"])
  def test_multi_stale_error_never_removes_foreign_marketplace(self):
    m = _hosts()
    with _TD() as t:
      p = _ce(t); dr = Path(t) / "user-data"
      with mock.patch.dict(m.os.environ, {"XDG_DATA_HOME": str(dr)}): _inst1(m, p)
      own = "chaos-engine-" + ("d" * 12); oroot, froot = dr / _MKT / own, Path(t) / "foreign-marketplace"
      state = {"owned": True}; calls = []
      def runner(cmd, **_opts):
        calls.append(list(cmd)); j = " ".join(cmd[1:])
        if _MKL in j:
          b = [f"- `foreign-marketplace` at {froot}: {_MJ}"]
          if state["owned"]: b.insert(0, f"- `{own}` at {oroot}: {_MJ}")
          return mock.Mock(returncode=1, stdout="", stderr=f"{_MKE}\n" + "\n".join(b))
        if _MKR in j:
          rm = cmd[cmd.index("remove") + 1]; self.assertEqual(own, rm); state["owned"] = False; return _mock_json({})
        raise AssertionError(cmd)
      with mock.patch.dict(m.os.environ, {"XDG_DATA_HOME": str(dr)}), self.assertRaisesRegex(RuntimeError, _MJ):
        m.activate_detected_plugins(p, runner=runner, which=lambda n: n if n == "codex" else None)
      self.assertEqual([own], [c[c.index("remove") + 1] for c in calls if _MKR in " ".join(c[1:])])
  def test_detected_plugin_status_prunes_stale_marketplaces_before_list(self):
    """#7559: doctor plugin status must prune CE-owned stales before marketplace list."""
    m = _hosts(); calls: list[str] = []
    def fake_cj(_e, args, _p, runner=None, timeout=None):
      del runner, timeout; calls.append(" ".join(args))
      if args[:3] == ["plugin", "marketplace", "list"]: return []
      if args[:2] == ["plugin", "list"]: return {"installed": []}
      raise AssertionError(args)
    with _TD() as t:
      p = Path(t); mk = "chaos-engine-aabbccddeeff"
      for n in _CE4: _plugin_manifest(p, n, "1.0.0")
      with mock.patch.object(m, "remove_stale_marketplace_before_activation", side_effect=lambda c, *_a, **_k: calls.append(f"prune:{c}")), mock.patch.object(m, "client_json", side_effect=fake_cj), mock.patch.object(m, "activation_contract", return_value=(p / "bundle", mk, f"chaos-engine@{mk}", "1.0.0")), mock.patch.object(m, "activation_plugins", return_value={n: {"id": f"{n}@{mk}", "version": "1.0.0", "source": p / f"plugins/{n}"} for n in _CE4}):
        st = m.detected_plugin_status(p, which=lambda n: "/bin/claude" if n == "claude" else None)
    self.assertIn("claude", st); self.assertEqual("prune:claude", calls[0]); self.assertIn("plugin marketplace list --json", calls)
  def test_activation_preserves_unclassified_broken_marketplace(self):
    m = _hosts()
    with _TD() as t:
      base = Path(t); cases = []
      for label in ("foreign", "unknown", "valid", "linked"):
        p = base / label / "consumer"; _mk_wt(p / _SK, "# ChaosEngine\n"); _inst1(m, p)
        _, mkt, _, _ = m.activation_contract(p); sr = p / ".chaos-engine-state/client-marketplace"
        rname, rroot = mkt, sr
        if label == "foreign": rname = "foreign-marketplace"
        elif label == "unknown": rroot = base / "unknown-marketplace-root"
        elif label == "valid": _mk_wt(sr / ".agents/plugins/marketplace.json", "{}\n")
        cases.append((label, p, rname, rroot))
      for label, p, rname, rroot in cases:
        calls = []
        rl = m.is_link_or_reparse
        with self.subTest(case=label), mock.patch.object(m, "is_link_or_reparse", side_effect=lambda x: (label == "linked" and Path(x) == rroot) or rl(x)), self.assertRaisesRegex(RuntimeError, _MJ):
          m.activate_detected_plugins(p, runner=lambda c, **_k: (calls.append(c), mock.Mock(returncode=1, stdout="", stderr=f"{_MKE} - `{rname}` at {rroot} {_MJ}"))[1], which=lambda n: n if n == "codex" else None)
        self.assertFalse(any(_MKR in " ".join(c[1:]) for c in calls))
  def test_failed_plugin_upgrade_restores_prior_bundle_and_activation_receipt(self):
    m = _hosts()
    with _TD() as t:
      p = _ce(t); m.install(p, core_commit="f" * 40)
      root, mkt, pid, old_ver = m.prepare_activation_bundle(p)
      m.record_client_activation(p, {"marketplaceName": mkt, "bundleRoot": str(root), "ownedClients": [], "pluginVersion": old_ver, "claudeLocalBefore": None})
      old_mf = root.joinpath("plugins/chaos-engine/.codex-plugin/plugin.json").read_bytes()
      m.install(p, core_commit="0" * 40); state = {"marketplace": True, "plugin": True}
      def runner(cmd, **_opts):
        j = " ".join(cmd[1:])
        if _MKL in j: v = {"marketplaces": [{"name": mkt, "root": str(root)}] if state["marketplace"] else []}
        elif _PLL in j: v = {"installed": [{"pluginId": pid, "installed": True, "enabled": True, "version": old_ver, "source": {"path": str(root / "plugins/chaos-engine")}}] if state["plugin"] else [], "available": []}
        elif _PLR in j: state["plugin"] = False; v = {}
        elif _MKR in j: state["marketplace"] = False; v = {}
        elif _PLA in j: return mock.Mock(returncode=1, stdout="", stderr="injected plugin upgrade failure")
        else: raise AssertionError(cmd)
        return _mock_json(v)
      with self.assertRaisesRegex(RuntimeError, "injected plugin upgrade failure"):
        m.activate_detected_plugins(p, runner=runner, which=lambda n: n if n == "codex" else None)
      self.assertEqual(old_ver, m.read_receipt(p)[0]["clientActivation"]["pluginVersion"])
      self.assertEqual(old_mf, root.joinpath("plugins/chaos-engine/.codex-plugin/plugin.json").read_bytes())
  def test_failed_host_upgrade_restores_runtime_modules_and_preserves_foreign_files(self):
    m = _hosts()
    with _TD() as t:
      p = _ce(t); _inst1(m, p); hooks = p / "plugins/chaos-engine/hooks"
      prior = {hp: hp.read_bytes() for hp in (hooks / "kernel.py", hooks / "lifecycle.py")}
      foreign = hooks / "foreign.py"; foreign.write_bytes(b"foreign-owned\n")
      rdc, raw = m.desired_content, m.atomic_write
      def changed(*a, **k):
        d = rdc(*a, **k); d["plugins/chaos-engine/hooks/kernel.py"] = b"new kernel\n"; d["plugins/chaos-engine/hooks/lifecycle.py"] = b"new lifecycle\n"; d["plugins/chaos-engine/skills/chaos-engine/SKILL.md"] = b"trigger\n"; return d
      def fail_at(root, path, content, before):
        if path.relative_to(root).as_posix() == "plugins/chaos-engine/skills/chaos-engine/SKILL.md": raise OSError("injected host upgrade failure")
        return raw(root, path, content, before)
      with mock.patch.object(m, "desired_content", side_effect=changed), mock.patch.object(m, "atomic_write", side_effect=fail_at), self.assertRaisesRegex(OSError, "injected host upgrade failure"):
        m.install(p, core_commit=_T2)
      for hp, exp in prior.items(): self.assertEqual(exp, hp.read_bytes(), hp.name)
      self.assertEqual(b"foreign-owned\n", foreign.read_bytes())
  def test_cached_chaos_plugin_requires_both_runtime_modules(self):
    m = _hosts()
    with _TDP() as root:
      src, inst = root / "source/chaos-engine", root / "installed/chaos-engine"
      req = ("hooks/guard.py", "hooks/kernel.py", "hooks/launch.js", "hooks/launch.py", "hooks/lifecycle.py", "hooks/entry_gate.py", "hooks/hook_dedupe.py", "hooks/matchers.json", "hooks/reflection.py", "hooks/session_scratch.py", "skills/chaos-engine/SKILL.md")
      for rel in req: _mk_wt(src / rel, rel); _mk_wt(inst / rel, rel)
      self.assertTrue(m.cached_plugin_matches(str(inst), src))
      for rel in ("hooks/kernel.py", "hooks/launch.js", "hooks/launch.py", "hooks/lifecycle.py", "hooks/matchers.json"):
        miss = inst / rel; miss.unlink()
        self.assertFalse(m.cached_plugin_matches(str(inst), src), rel); _wt(miss, rel)
  def setUp(self):
    self.runtime_state = tempfile.TemporaryDirectory()
    self.runtime_environment = mock.patch.dict(os.environ, {"LOCALAPPDATA": self.runtime_state.name, "XDG_DATA_HOME": self.runtime_state.name, "CHAOSENGINE_JAVA": "", "CHAOSENGINE_MAVEN_TOOLS_MCP_JAR": "", "JAVA_HOME": ""}, clear=False)
    self.runtime_environment.start()
  def tearDown(self): self.runtime_environment.stop(); self.runtime_state.cleanup()
  def _assert_ms(self, m, p, exp=_RR): self.assertEqual(exp, _ms(m, p))
  def _assert_mt(self, m, r, exp="invalid"): self.assertEqual(exp, _mt_st(m, r))
  def _assert_blocked(self, completed, token, absent=None, *, check_rc=True, stderr=True):
    rendered = _out(completed) if stderr else completed.stdout
    if check_rc: self.assertNotEqual(0, completed.returncode, rendered)
    payload = json.loads(completed.stdout)
    self.assertIn("block", {payload.get("decision"), payload.get("permissionDecision")})
    self.assertIn(token, rendered)
    if absent is not None:
      self.assertNotIn(absent, rendered)
    return payload
  def _symlink_or_skip(self, link: Path, target: Path, *, is_dir: bool = True):
    try:
      link.symlink_to(target, target_is_directory=is_dir)
    except OSError as error:
      self.skipTest(f"directory links unavailable: {error}" if is_dir else f"symlinks unavailable: {error}")
  def _shaft_resolver(self, temporary: str, body: str) -> Path:
    shaft = Path(temporary) / "shaft"
    _mk_wt(shaft / "tools/repository-map/resolve_mempalace.py", body)
    return shaft
  def _assert_hook_merge_preserves(self, relative: str):
    module = _hosts()
    with _TmpConsumer() as project:
      hook_path = project / relative
      original = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "user-hook"}]}]}}
      _mk(hook_path.parent); _wj(hook_path, original)
      module.install(project)
      merged = _rj(hook_path)
      self.assertEqual("user-hook", merged["hooks"]["SessionStart"][0]["hooks"][0]["command"])
      self.assertGreater(len(merged["hooks"]["SessionStart"]), 1)
      self.assertIn("Stop", merged["hooks"])
      module.uninstall(project)
      self.assertEqual(original, _rj(hook_path))
  def test_validate_path_rejects_a_path_outside_the_project(self):
    module = _hosts()
    with _TDP() as root:
      project = root / "consumer"
      project.mkdir()
      with self.assertRaisesRegex(ValueError, "escapes the project"):
        module.validate_path(project, root / "outside.txt")
  def test_five_host_adapters_route_to_one_installed_skill(self):
    module = _hosts()
    with _TD() as temporary:
      project = Path(temporary) / "consumer"
      core = project / ".chaos-engine"
      core.joinpath("skills/chaos-engine").mkdir(parents=True)
      core.joinpath("skills/chaos-engine/SKILL.md").write_text("# ChaosEngine\n")
      receipt = module.install(project)
      expected = {
          "codex": project / ".agents/skills/chaos-engine/SKILL.md",
          "claude": project / ".claude/skills/chaos-engine/SKILL.md",
          "grok": project / "AGENTS.md",
          "antigravity": project / "AGENTS.md",
          "gemini": project / ".agents/skills/chaos-engine/SKILL.md",
          "copilot": project / ".github/skills/chaos-engine/SKILL.md",
      }
      self.assertEqual(set(expected), set(receipt["hosts"]))
      self.assertEqual(".agents/skills/chaos-engine/SKILL.md", receipt["hosts"]["gemini"])
      for path in expected.values():
        self.assertIn(".chaos-engine", _rt(path))
      self.assertFalse((project / ".gemini/skills/chaos-engine/SKILL.md").is_file())
  def test_gemini_settings_omit_windows_mcp_keys_and_skill_is_not_duplicated(self):
    module = _hosts()
    with _TmpConsumer() as project:
      _inst1(module, project)
      text = project.joinpath(".gemini/settings.json").read_text(encoding="utf-8")
      settings = json.loads(text)
      self.assertNotIn("commandWindows", text)
      self.assertNotIn("argsWindows", text)
      for name in ("chaosengine-memory", "chaosengine-mempalace"):
        server = settings["mcpServers"][name]
        self.assertIn("command", server)
        self.assertIn("args", server)
        self.assertIn(".chaos-engine/tool.py", server["args"])
      self.assertTrue((project / ".agents/skills/chaos-engine/SKILL.md").is_file())
      self.assertFalse((project / ".gemini/skills/chaos-engine/SKILL.md").is_file())
      self.assertIn("commandWindows", project.joinpath(".mcp.json").read_text(encoding="utf-8"))
      codex = _rt(project.joinpath(".codex/config.toml"))
      self.assertIn('commandWindows = "py"', codex)
      planted = b"---\nname: chaos-engine\n---\n\nOld gemini skill.\n"
      skill = project / ".gemini/skills/chaos-engine/SKILL.md"
      _mk(skill.parent)
      skill.write_bytes(planted)
      receipt, _raw = module.read_receipt(project)
      after = module.decode_images(receipt["after"], nullable=True)
      before = module.decode_images(receipt["before"], nullable=True)
      after[".gemini/skills/chaos-engine/SKILL.md"] = planted
      before[".gemini/skills/chaos-engine/SKILL.md"] = None
      receipt["after"] = module.encode_images(after)
      receipt["before"] = module.encode_images(before)
      hosts = dict(receipt["hosts"])
      hosts["gemini"] = ".gemini/skills/chaos-engine/SKILL.md"
      receipt["hosts"] = hosts
      _write_receipt(module, project, receipt)
      upgraded = module.install(project, core_commit="2" * 40)
      self.assertFalse(skill.is_file())
      self.assertEqual(".agents/skills/chaos-engine/SKILL.md", upgraded["hosts"]["gemini"])
      upgraded_text = project.joinpath(".gemini/settings.json").read_text(encoding="utf-8")
      self.assertNotIn("commandWindows", upgraded_text)
      self.assertNotIn("argsWindows", upgraded_text)
  def test_host_configs_use_project_relative_local_runtime_launchers(self):
    module = _hosts()
    with _TmpConsumer() as project:
      module.install(project)
      claude = _rj(project.joinpath(".mcp.json"))
      gemini = _rj(project.joinpath(".gemini/settings.json"))
      codex = _rt(project.joinpath(".codex/config.toml"))
      for config in (claude, gemini):
        servers = config["mcpServers"]
        self.assertEqual({"chaosengine-memory", "chaosengine-mempalace", "context7", "chrome-devtools-mcp", }, set(servers))
        self.assertEqual({"url": "https://mcp.context7.com/mcp"}, servers["context7"])
        cdp = servers["chrome-devtools-mcp"]
        self.assertEqual("npx", cdp["command"])
        self.assertIn("chrome-devtools-mcp@1.12.0", cdp["args"])
        self.assertIn("--no-usage-statistics", cdp["args"])
        self.assertIn("--no-performance-crux", cdp["args"])
        command, prefix = module.interpreter()
        for name in ("chaosengine-memory", "chaosengine-mempalace"):
          server = servers[name]
          self.assertEqual(command, server["command"])
          if prefix:
            self.assertEqual(prefix[0], server["args"][0])
          else:
            self.assertNotEqual("-3", server["args"][0])
          self.assertIn(".chaos-engine/tool.py", server["args"])
          if config is gemini:
            self.assertNotIn("commandWindows", server)
            self.assertNotIn("argsWindows", server)
          else:
            self.assertEqual("py", server["commandWindows"])
            self.assertEqual("-3", server["argsWindows"][0])
            self.assertIn(".chaos-engine/tool.py", server["argsWindows"])
        mempalace = servers["chaosengine-mempalace"]
        self.assertEqual([*prefix, ".chaos-engine/tool.py", "mempalace-mcp"], mempalace["args"])
        self.assertEqual(module.MEMPALACE_MCP_ENV, mempalace["env"])
      self.assertIn('[mcp_servers."chaosengine-memory"]', codex)
      self.assertIn('".chaos-engine/tool.py", "memory-mcp"]', codex)
      self.assertNotIn(".chaos-engine-state/mempalace", str(claude))
      self.assertNotIn('"--palace"', codex)
      self.assertIn("MEMPALACE_BACKEND = \"sqlite_exact\"", codex)
      self.assertIn("MEMPALACE_EMBEDDING_MODEL = \"minilm\"", codex)
  def test_claude_fresh_install_registers_post_compact(self):
    module = _hosts()
    self.assertIn("PreCompact", module.CLAUDE_HOOK_EVENTS)
    self.assertIn("PostCompact", module.CLAUDE_HOOK_EVENTS)
    self.assertIn("PermissionRequest", module.CLAUDE_HOOK_EVENTS)
    self.assertIn("Elicitation", module.CLAUDE_HOOK_EVENTS)
    self.assertIn("PreSkillShellCommand", module.CLAUDE_HOOK_EVENTS)
    self.assertIn("InstructionsLoaded", module.CLAUDE_HOOK_EVENTS)
    lifecycle = load_unregistered("chaos_engine_lifecycle_events_274", hooks_root(ROOT) / "lifecycle.py")
    self.assertIn("PreSkillShellCommand", lifecycle.LIFECYCLE_EVENTS)
    self.assertIn("InstructionsLoaded", lifecycle.LIFECYCLE_EVENTS)
    document = json.loads(module.lifecycle_hooks_document("claude"))
    for name in ("PreSkillShellCommand", "PermissionRequest", "InstructionsLoaded", "Elicitation"):
      self.assertIn(name, document["hooks"])
    for field in ("command", "commandWindows"):
      command = document["hooks"]["PostCompact"][0]["hooks"][0][field]
      self.assertLessEqual(len(command), module.HOOK_COMMAND_MAX_CHARS, field)
      self.assertNotIn("PermissionRequest", command)
      self.assertNotIn("Elicitation", command)
  def test_lifecycle_hook_denies_outside_an_installed_project(self):
    module = _hosts()
    document = json.loads(module.lifecycle_hooks_document("codex"))
    handler = document["hooks"]["PreToolUse"][0]["hooks"][0]
    command = handler["commandWindows"] if os.name == "nt" else handler["command"]
    with _TD() as temporary:
      self._seed_launch(temporary)
      completed = subprocess.run(  # nosec B602 - generated fixed hook command.
          command,
          shell=True,
          cwd=temporary,
          input=json.dumps({"hook_event_name": "PreToolUse"}),
          capture_output=True,
          text=True,
          check=False,
      )
    self.assertNotEqual(0, completed.returncode, completed.stdout)
    payload = self._assert_blocked(completed, module.LAUNCH_GUARD_UNAVAILABLE, check_rc=False)
    self.assertNotEqual({}, payload)
  def _glc(self, m): return self._guard_locator_command(m)
  def _guard_locator_command(self, module):
    return module.chaos_guard_locator_command(windows=os.name == "nt", host="codex")
  def _plant_guard_later(self, root, delay_s=0.35):
    del delay_s
    destination = Path(root) / ".chaos-engine" / "hooks"
    _mk(destination)
    _wt(destination / "guard.py", "print('{}')\n")
  def _seed_launch(self, root):
    """#7667/#1211: short commands need launch.py and static run.* under cwd."""
    dest = Path(root) / ".chaos-engine" / "hooks"
    _mk(dest)
    for name in ("launch.py", "run.sh", "run.ps1", "run.py"):
      target = dest / name
      source = hooks_root(ROOT) / name
      if not target.exists():
        target.write_bytes(source.read_bytes())
  def _run_locator(self, command, cwd, env, timeout=15):
    self._seed_launch(cwd)
    return subprocess.run(  # nosec B602 - generated fixed hook command.
        command,
        shell=True,
        cwd=cwd,
        input=json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"}),
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=timeout,
    )
  def test_lifecycle_hook_waits_then_runs_when_guard_reappears_during_install(self):
    """#7425: journal present → wait for guard.py instead of permanent deny."""
    module = _hosts()
    command = self._glc(module)
    with _TD() as temporary:
      root = Path(temporary)
      _wt(root / ".chaos-engine.transaction.json", '{"operation":"update","commit":"abc"}\n')
      guard = root / ".chaos-engine" / "hooks" / "guard.py"
      env = {**os.environ, "CHAOS_ENGINE_GUARD_WAIT_MS": "3000"}
      self._plant_guard_later(root)
      completed = self._run_locator(command, temporary, env)
      rendered = _out(completed)
      self.assertNotIn(module.LAUNCH_GUARD_UNAVAILABLE, rendered, rendered)
      self.assertNotIn(module.LAUNCH_GUARD_TEMPORARILY_UNAVAILABLE, rendered, rendered)
      self.assertEqual(0, completed.returncode, rendered)
      self.assertTrue(guard.is_file())
  def test_lifecycle_hook_temp_denies_after_wait_when_install_marker_stays(self):
    """#7425: timeout with journal still present → temporary retryable deny."""
    module = _hosts()
    command = self._glc(module)
    with _TD() as temporary:
      root = Path(temporary)
      _wt(root / ".chaos-engine.transaction.json", '{"operation":"update","commit":"abc"}\n')
      env = {**os.environ, "CHAOS_ENGINE_GUARD_WAIT_MS": "400"}
      completed = self._run_locator(command, temporary, env)
    self._assert_blocked(completed, module.LAUNCH_GUARD_TEMPORARILY_UNAVAILABLE, "repair the original installation")
  def test_lifecycle_hook_backup_next_marker_temp_and_success(self):
    """#7492: .chaos-engine.backup.next drives wait (timeout TEMP + success)."""
    module = _hosts()
    command = self._glc(module)
    with _TD() as temporary:
      root = Path(temporary)
      (root / ".chaos-engine.backup.next").mkdir()
      env = {**os.environ, "CHAOS_ENGINE_GUARD_WAIT_MS": "400"}
      timed = self._run_locator(command, temporary, env)
      self._assert_blocked(timed, module.LAUNCH_GUARD_TEMPORARILY_UNAVAILABLE, check_rc=False)
      env_ok = {**os.environ, "CHAOS_ENGINE_GUARD_WAIT_MS": "3000"}
      self._plant_guard_later(root)
      ok = self._run_locator(command, temporary, env_ok)
      self.assertEqual(0, ok.returncode, ok.stdout + ok.stderr)
  def test_lifecycle_hook_stage_marker_temp_and_success(self):
    """#7492: .chaos-engine-stage-* drives wait (timeout TEMP + success)."""
    module = _hosts()
    command = self._glc(module)
    with _TD() as temporary:
      root = Path(temporary)
      (root / ".chaos-engine-stage-abc").mkdir()
      env = {**os.environ, "CHAOS_ENGINE_GUARD_WAIT_MS": "400"}
      timed = self._run_locator(command, temporary, env)
      self.assertIn(module.LAUNCH_GUARD_TEMPORARILY_UNAVAILABLE, timed.stdout + timed.stderr)
      env_ok = {**os.environ, "CHAOS_ENGINE_GUARD_WAIT_MS": "3000"}
      self._plant_guard_later(root)
      ok = self._run_locator(command, temporary, env_ok)
      self.assertEqual(0, ok.returncode, ok.stdout + ok.stderr)
  def test_lifecycle_hook_markers_cleared_mid_wait_permanent_deny(self):
    """#7492: markers gone after deadline → permanent deny (re-sample)."""
    module = _hosts()
    command = self._glc(module)
    with _TD() as temporary:
      root = Path(temporary)
      marker = root / ".chaos-engine.transaction.json"
      _wt(marker, '{"operation":"update"}\n')
      threading.Timer(0.05, marker.unlink, kwargs={"missing_ok": True}).start()
      env = {**os.environ, "CHAOS_ENGINE_GUARD_WAIT_MS": "400"}
      completed = self._run_locator(command, temporary, env)
    self._assert_blocked(completed, module.LAUNCH_GUARD_UNAVAILABLE, module.LAUNCH_GUARD_TEMPORARILY_UNAVAILABLE)
  def test_lifecycle_hook_invalid_wait_ms_still_emits_deny_json(self):
    """#7492: CHAOS_ENGINE_GUARD_WAIT_MS garbage → JSON deny; parse defaults to 60s."""
    module = _hosts()
    command = self._glc(module)
    with _TD() as temporary:
      env = {**os.environ, "CHAOS_ENGINE_GUARD_WAIT_MS": "not-a-number"}
      completed = self._run_locator(command, temporary, env)
    self.assertTrue(completed.stdout.strip(), completed.stderr)
    self._assert_blocked(completed, module.LAUNCH_GUARD_UNAVAILABLE, check_rc=False, stderr=False)
    self.assertEqual(60.0, module.guard_wait_budget_seconds("not-a-number"))
    self.assertEqual(60.0, module.guard_wait_budget_seconds("nan"))
    self.assertEqual(0.0, module.guard_wait_budget_seconds("-5"))
    self.assertEqual(600.0, module.guard_wait_budget_seconds("9999999"))
    script = module._locator_script("codex")
    self.assertIn("wait_budget_s", script)
    self.assertIn("except (TypeError,ValueError)", script)
  def test_lifecycle_hook_invalid_wait_ms_with_markers_waits(self):
    """#7492/#7434: markers + invalid WAIT_MS must not NaN-instant; default 60s (JS parity)."""
    module = _hosts()
    command = self._glc(module)
    with _TD() as temporary:
      self._seed_launch(temporary)
      _wt(Path(temporary, ".chaos-engine.transaction.json"), '{"operation":"install"}\n')
      env = {**os.environ, "CHAOS_ENGINE_GUARD_WAIT_MS": "not-a-number"}
      planter = subprocess.Popen(  # nosec B602 - generated fixed hook command.
          command,
          shell=True,
          cwd=temporary,
          stdin=subprocess.PIPE,
          stdout=subprocess.PIPE,
          stderr=subprocess.PIPE,
          env=env,
          text=True,
      )
      try:
        planter.stdin.write(json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"}))
        planter.stdin.close()
        try:
          planter.wait(timeout=0.35)
        except subprocess.TimeoutExpired:
          pass
        self.assertIsNone(planter.poll(), "invalid WAIT_MS with markers must wait (default 60s), not NaN-instant exit")
      finally:
        if planter.poll() is None:
          planter.kill()
        try:
          planter.communicate(timeout=5)
        except Exception:
          with contextlib.suppress(Exception):
            if planter.stdout:
              planter.stdout.close()
            if planter.stderr:
              planter.stderr.close()
          with contextlib.suppress(Exception):
            planter.wait(timeout=5)
    self.assertEqual(60.0, module.guard_wait_budget_seconds("not-a-number"))
  def test_lifecycle_hook_negative_wait_ms_with_markers_temps_immediately(self):
    """#7434: negative WAIT_MS → 0s budget; markers still present → TEMP deny."""
    module = _hosts()
    command = self._glc(module)
    with _TD() as temporary:
      _wt(Path(temporary, ".chaos-engine.transaction.json"), '{"operation":"install"}\n')
      env = {**os.environ, "CHAOS_ENGINE_GUARD_WAIT_MS": "-5"}
      completed = self._run_locator(command, temporary, env)
    self._assert_blocked(completed, module.LAUNCH_GUARD_TEMPORARILY_UNAVAILABLE, module.LAUNCH_GUARD_UNAVAILABLE)
    self.assertEqual(0.0, module.guard_wait_budget_seconds("-5"))
  def test_inline_launch_reports_missing_cwd_without_private_paths(self):
    module = _hosts()
    launch = str((hooks_root(ROOT) / "launch.py").resolve())
    event = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"})
    with _TD() as temporary:
      gone = Path(temporary) / "missing-cwd"
      gone.mkdir()
      private = str(gone.resolve())
      probe = (
          "import json, os, shutil, subprocess, sys\n"
          "from pathlib import Path\n"
          f"target = Path({private!r})\n"
          "os.chdir(target)\n"
          "shutil.rmtree(target)\n"
          "completed = subprocess.run(\n"
          f"    [sys.executable, {launch!r}, 'codex'], input={event!r},\n"
          "    capture_output=True, text=True, check=False,\n"
          ")\n"
          "print(completed.returncode)\n"
          "print(completed.stdout, end='')\n"
          "print(completed.stderr, end='', file=sys.stderr)\n"
      )
      completed = subprocess.run(  # nosec B603 - fixed local interpreter probe.
          [os.sys.executable, "-c", probe],
          capture_output=True,
          text=True,
          check=False,
      )
    self.assertEqual(0, completed.returncode, completed.stderr)
    lines = completed.stdout.splitlines()
    self.assertGreaterEqual(len(lines), 2, completed.stdout)
    self.assertNotEqual("0", lines[0])
    payload = json.loads("\n".join(lines[1:]))
    rendered = _out(completed)
    self.assertEqual("block", payload.get("decision"))
    self.assertIn(module.LAUNCH_CWD_UNAVAILABLE, rendered)
    self.assertIn("repository working directory unavailable", rendered)
    self.assertNotIn(private, rendered)
    self.assertNotRegex(rendered, r"(?i)\b(git clone|remount|worktree add|os\.chdir\()\b")
  def test_is_unusable_launch_cwd_detects_missing_path(self):
    """#7515: ghost-cwd helper treats a deleted path as unusable."""
    module = _hosts()
    with _TD() as temporary:
      gone = Path(temporary) / "ghost-cwd"
      gone.mkdir()
      private = gone.resolve()
      self.assertFalse(module.is_unusable_launch_cwd(private))
      shutil.rmtree(private)
      self.assertTrue(module.is_unusable_launch_cwd(private))
      self.assertNotIn(str(private), module.LAUNCH_CWD_UNAVAILABLE)
  def test_inline_launch_denies_ghost_cwd_without_parent_walk(self):
    """#7515: getcwd returning a deleted path must deny CWD, not walk to a repo guard."""
    module = _hosts()
    script = module._locator_script("codex")
    self.assertIn("def usable_cwd():", script)
    self.assertIn("missing=not start.exists()", script)
    event = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"})
    with tempfile.TemporaryDirectory(dir=str(ROOT)) as temporary:
      gone = Path(temporary) / "missing-cwd"
      gone.mkdir()
      private = str(gone.resolve())
      shutil.rmtree(gone)
      probe = ("import pathlib, sys\n" f"private = {private!r}\n" "pathlib.Path.cwd = classmethod(lambda cls: cls(private))\n" f"script = {script!r}\n" "exec(script)\n")
      completed = subprocess.run(  # nosec B603 - fixed local interpreter probe.
          [os.sys.executable, "-c", probe],
          input=event,
          capture_output=True,
          text=True,
          check=False,
      )
    rendered = _out(completed)
    self.assertNotEqual(0, completed.returncode, rendered)
    payload = json.loads(completed.stdout)
    self.assertEqual("block", payload.get("decision"))
    self.assertEqual(module.LAUNCH_CWD_UNAVAILABLE, payload.get("reason"))
    self.assertIn(module.LAUNCH_CWD_UNAVAILABLE, rendered)
    self.assertNotIn(module.LAUNCH_GUARD_UNAVAILABLE, rendered)
    self.assertNotIn(private, rendered)
  def test_launch_preflight_maps_stale_and_disconnected_errnos(self):
    module = _hosts()
    for code in (errno.ENOENT, getattr(errno, "ESTALE", 116), getattr(errno, "ENOTCONN", 107)):
      self.assertTrue(module.is_cwd_unavailable_errno(code), code)
    launch = _rt(hooks_root(ROOT) / "launch.py")
    for token in ("ESTALE", "ENOTCONN", "ENOENT"):
      self.assertIn(token, launch)
    self.assertIn("repository working directory unavailable", launch)
    for forbidden in ("git clone", "worktree add", "os.chdir(", "subprocess"):
      self.assertNotIn(forbidden, launch)
  def test_generated_host_hooks_share_preventive_and_observational_matchers(self):
    module = _hosts()
    preventive = module.PRE_TOOL_MATCHER
    observational = module.POST_TOOL_MATCHER
    for tool in ("Read", "read_file", "Grep", "Glob", "list_dir"):
      self.assertIsNotNone(re.fullmatch(preventive, tool), tool)
    for tool in ("WebSearch", "WebFetch", "web__run"):
      self.assertIsNone(re.fullmatch(preventive, tool), tool)
      self.assertIsNone(re.fullmatch(observational, tool), tool)
    for tool in ("TodoWrite", "TaskCreate", "TaskUpdate", "update_plan", "todowrite", "write_todos"):
      self.assertIsNone(re.fullmatch(preventive, tool), tool)
      self.assertIsNotNone(re.fullmatch(observational, tool), tool)
    for tool in ("Bash", "PowerShell", "apply_patch", "Write", "spawn_agent"):
      self.assertIsNotNone(re.fullmatch(preventive, tool), tool)
    for host in ("codex", "claude", "grok"):
      hooks = json.loads(module.lifecycle_hooks_document(host))["hooks"]
      self.assertEqual(preventive, hooks["PreToolUse"][0]["matcher"])
      self.assertEqual(observational, hooks["PostToolUse"][0]["matcher"])
      if host == "codex":
        self.assertNotIn("PostToolUseFailure", hooks)
      else:
        self.assertEqual(observational, hooks["PostToolUseFailure"][0]["matcher"])
    claude_hooks = _rj(OVERLAY / ".claude/settings.json")["hooks"]
    codex_hooks = _rj(OVERLAY / ".codex/hooks.json")["hooks"]
    for hooks in (claude_hooks, codex_hooks):
      self.assertEqual(preventive, hooks["PreToolUse"][0]["matcher"])
      self.assertEqual(observational, hooks["PostToolUse"][0]["matcher"])
    self.assertEqual(observational, claude_hooks["PostToolUseFailure"][0]["matcher"])
    self.assertNotIn("PostToolUseFailure", codex_hooks)
    gemini = json.loads(module.gemini_hooks_document())["hooks"]
    self.assertEqual(preventive, gemini["BeforeTool"][0]["matcher"])
    self.assertEqual(observational, gemini["AfterTool"][0]["matcher"])
    launcher = _rt(hooks_root(ROOT) / "launch.js")
    self.assertLess(launcher.index("matchesHook()"), launcher.index("guardPath();"))
    self.assertIn("matchers.json", launcher)
  def test_plugin_marketplace_preserves_unrelated_entries(self):
    module = _hosts()
    with _TmpConsumer() as project:
      marketplace_path = project / ".agents/plugins/marketplace.json"
      marketplace_path.parent.mkdir(parents=True)
      original = {
          "name": "project",
          "interface": {"displayName": "Project"},
          "plugins": [{"name": "unrelated", "source": {"source": "local", "path": "vendor/unrelated"}, "policy": {"installation": "AVAILABLE", "authentication": "ON_USE"}, "category": "Developer Tools", }],
      }
      _wj(marketplace_path, original)
      module.install(project)
      merged = _rj(marketplace_path)
      self.assertEqual(["unrelated", "chaos-engine", "caveman", "ponytail", "icm-architect"], [item["name"] for item in merged["plugins"]])
      self.assertEqual("plugins/chaos-engine", merged["plugins"][1]["source"]["path"])
      for item in merged["plugins"]:
        if item["name"] in {"chaos-engine", "caveman", "ponytail", "icm-architect"}:
          path = item["source"]["path"]
          self.assertEqual(f"plugins/{item['name']}", path)
          self.assertNotIn(".", path.split("/"))
      module.uninstall(project)
      self.assertEqual(original, _rj(marketplace_path))
  def test_added_host_route_upgrades_without_rewriting_shared_routes(self):
    module = _hosts()
    with _TmpConsumer() as project:
      _inst1(module, project)
      receipt, _raw = module.read_receipt(project)
      previous = dict(receipt["hosts"])
      del previous["antigravity"]
      previous["gemini"] = ".gemini/skills/chaos-engine/SKILL.md"
      receipt["hosts"] = previous
      _write_receipt(module, project, receipt)
      upgraded = module.install(project, core_commit="2" * 40)
      self.assertEqual(module.host_routes()["antigravity"], "AGENTS.md")
      self.assertEqual(".agents/skills/chaos-engine/SKILL.md", module.host_routes()["gemini"])
      self.assertFalse((project / ".gemini/skills/chaos-engine/SKILL.md").is_file())
      self.assertEqual(module.host_routes(), upgraded["hosts"])
      self.assertEqual(module.host_routes(), module.read_receipt(project)[0]["hosts"])
      self.assertEqual("healthy", module.verify(project, core_commit="2" * 40)["status"])
  def test_legacy_host_receipt_updates_to_complete_harness(self):
    module = _hosts()
    legacy_paths = (
        ".agents/skills/chaos-engine/SKILL.md",
        ".claude/skills/chaos-engine/SKILL.md",
        ".gemini/skills/chaos-engine/SKILL.md",
        ".github/skills/chaos-engine/SKILL.md",
        "AGENTS.md",
        "CLAUDE.md",
        "GEMINI.md",
        ".github/copilot-instructions.md",
        ".mcp.json",
        ".gemini/settings.json",
        ".codex/config.toml",
    )
    with _TmpConsumer() as project:
      _inst1(module, project)
      receipt, _ = module.read_receipt(project)
      for field in ("before", "after"):
        receipt[field] = {path: value for path, value in receipt[field].items() if path in legacy_paths}
      receipt["createdDirectories"] = []
      for relative in set(module.managed_paths()) - set(legacy_paths):
        path = project / relative
        if path.is_file():
          path.unlink()
      _wt(project.joinpath(".gitignore"), "user-owned-rule/\n")
      _write_receipt(module, project, receipt)
      receipt = module.install(project, core_commit="2" * 40)
      self.assertEqual(set(module.managed_paths()), set(receipt["after"]))
      installed_hook = project / "plugins/chaos-engine/hooks/session_scratch.py"
      self.assertTrue(installed_hook.is_file())
      self.assertEqual((hooks_root(ROOT) / "session_scratch.py").read_bytes(), installed_hook.read_bytes())
      for name in ("entry_gate.py", "hook_dedupe.py"):
        installed_hook = project / "plugins/chaos-engine/hooks" / name
        self.assertTrue(installed_hook.is_file(), name)
        self.assertEqual((hooks_root(ROOT) / name).read_bytes(), installed_hook.read_bytes(), name)
      self.assertEqual("healthy", module.verify(project, core_commit="2" * 40)["status"])
      self.assertTrue(project.joinpath(".gitignore").read_text().startswith("user-owned-rule/"))
  def test_codex_hooks_preserve_unrelated_events(self):
    self._assert_hook_merge_preserves(".codex/hooks.json")
  def test_source_repository_registers_copilot_hooks_through_kernel_launcher(self):
    def module_hosts():
      return _hosts()
    document = _rj(OVERLAY / ".github/hooks/chaos-engine.json")
    self.assertEqual(1, document["version"])
    self.assertEqual(_COPILOT_HOOK_EVENTS, set(document["hooks"]))
    for event, handlers in document["hooks"].items():
      self.assertEqual(1, len(handlers))
      self.assertEqual(module_hosts().copilot_launcher_command(event), handlers[0]["bash"])
      self.assertEqual(module_hosts().chaos_guard_locator_command(windows=True, host="copilot", event=event), handlers[0]["powershell"])
      self.assertEqual(".", handlers[0]["cwd"])
      self.assertEqual(30, handlers[0]["timeoutSec"])
      self.assertEqual("command", handlers[0]["type"])
      self.assertNotIn("matcher", handlers[0])
      self.assertNotIn("http", str(handlers[0].get("type")))
      self.assertNotIn("node ", handlers[0]["bash"])
  def test_grok_hooks_preserve_unrelated_events(self):
    self._assert_hook_merge_preserves(".grok/hooks/lifecycle.json")
  def test_copilot_cli_hooks_preserve_foreign_handlers_and_metadata(self):
    module = _hosts()
    with _TmpConsumer() as project:
      hook_path = project / ".github/hooks/chaos-engine.json"
      hook_path.parent.mkdir(parents=True)
      original = {"version": 1, "ownerMetadata": {"preserve": True}, "hooks": {"SessionStart": [{"type": "command", "bash": "python tools/user-hook.py"}]}, }
      _wj(hook_path, original)
      module.install(project)
      merged = _rj(hook_path)
      self.assertEqual({"preserve": True}, merged["ownerMetadata"])
      self.assertEqual("python tools/user-hook.py", merged["hooks"]["SessionStart"][0]["bash"])
      self.assertEqual(1, len(merged["hooks"]["SessionStart"]))
      self.assertIn("sessionStart", merged["hooks"])
      self.assertIn("preToolUse", merged["hooks"])
      module.uninstall(project)
      self.assertEqual(original, _rj(hook_path))
  def test_hook_cleanup_removes_only_owned_handlers_from_mixed_group(self):
    module = _hosts()
    source = {
        "hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "python .chaos-engine/hooks/guard.py"}, {"type": "command", "command": "python tools/my-guard.py"}, ], }],
            "Custom": [{"hooks": [{"type": "command", "command": "python tools/scripts/agents/guard.py.backup"}]}],
        }
    }
    cleaned = json.loads(module.without_chaos_hooks(json.dumps(source).encode(), "test"))
    self.assertEqual("python tools/my-guard.py", cleaned["hooks"]["PreToolUse"][0]["hooks"][0]["command"])
    self.assertIn("Custom", cleaned["hooks"])
  def test_hook_content_strips_owned_commands_before_append(self):
    module = _hosts()
    before = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python3 .chaos-engine/hooks/guard.py"}, {"type": "command", "command": "python3 tools/keep.py"}, ], }], }, }
    desired = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python3 .chaos-engine/hooks/launch.py"}, ], }], }, }
    merged = json.loads(module.hook_content(json.dumps(before).encode(), json.dumps(desired).encode(), "Grok"))
    commands = [hook["command"] for group in merged["hooks"]["Stop"] for hook in group["hooks"]]
    self.assertIn("python3 tools/keep.py", commands)
    self.assertIn("python3 .chaos-engine/hooks/launch.py", commands)
    self.assertNotIn("python3 .chaos-engine/hooks/guard.py", commands)
  def test_old_chaosengine_instruction_block_is_replaced(self):
    module = _hosts()
    module.consume_merge_handoffs()
    old = ("<!-- CHAOSENGINE:START -->\n" "Old router. Load `.chaos-engine/skills/chaos-engine/SKILL.md`.\n" "<!-- CHAOSENGINE:END -->\n")
    block = module.agents_md_block(project=ROOT)
    merged = module.merge_instruction(("Owner rule stays.\n" + old).encode(), block, relative="AGENTS.md").decode()
    self.assertIn("Owner rule stays.", merged)
    self.assertNotIn("Old router.", merged)
    self.assertIn("Before every task, follow the canonical", merged)
    self.assertEqual([], module.consume_merge_handoffs())
    foreign = ("<!-- CHAOSENGINE:START -->\n" "This is my own note.\n" "<!-- CHAOSENGINE:END -->\n")
    kept = module.merge_instruction(foreign.encode(), block, relative="AGENTS.md")
    self.assertEqual(foreign.encode(), kept)
    self.assertTrue(module.consume_merge_handoffs())
  def test_upgrade_removes_matching_retired_receipt_files_and_keeps_edits(self):
    import base64
    module = _hosts()
    with _TmpConsumer() as project:
      _inst1(module, project)
      receipt, _raw = module.read_receipt(project)
      retired = "plugins/chaos-engine/hooks/old_guard.py"
      edited = "plugins/chaos-engine/hooks/user_note.py"
      old_bytes = b"old-chaos-hook\n"
      recorded = b"recorded-note\n"
      changed = b"user edited\n"
      receipt["after"][retired] = base64.b64encode(old_bytes).decode("ascii")
      receipt["after"][edited] = base64.b64encode(recorded).decode("ascii")
      (project / retired).write_bytes(old_bytes)
      (project / edited).write_bytes(changed)
      _write_receipt(module, project, receipt)
      module.install(project, core_commit="2" * 40)
      self.assertFalse((project / retired).exists())
      self.assertEqual(changed, (project / edited).read_bytes())
      self.assertTrue((project / "plugins/chaos-engine/hooks/guard.py").is_file())
  def test_unrelated_claude_marketplace_coexists_and_uninstall_restores_exact_bytes(self):
    module = _hosts()
    with _TmpConsumer() as project:
      path = project / ".claude-plugin/marketplace.json"
      path.parent.mkdir(parents=True)
      original = b'{\n  "name": "user-marketplace",\n  "owner": {"name": "User"},\n  "custom": true,\n  "plugins": [{"name": "user-plugin", "source": "./user"}]\n}\n'
      path.write_bytes(original)
      module.install(project)
      installed = json.loads(_rt(path))
      self.assertEqual("user-marketplace", installed["name"])
      self.assertEqual({"name": "User"}, installed["owner"])
      self.assertTrue(installed["custom"])
      self.assertEqual("user-plugin", installed["plugins"][0]["name"])
      self.assertEqual(["chaos-engine", module.CAVEMAN_PLUGIN_NAME, module.PONYTAIL_PLUGIN_NAME, module.ICM_ARCHITECT_PLUGIN_NAME, ], [item["name"] for item in installed["plugins"][1:]])
      module.uninstall(project)
      self.assertEqual(original, path.read_bytes())
  def test_known_claude_plugin_version_is_normalized_without_losing_foreign_plugins(self):
    module = _hosts()
    module.consume_merge_handoffs()
    before = _none_map(module)
    before[".claude-plugin/marketplace.json"] = json.dumps(
        {
            "name": "user-marketplace",
            "plugins": [
                {"name": "user-plugin", "source": "./user", "permissions": ["keep"]},
                {"name": "chaos-engine", "source": "./plugins/chaos-engine", "description": "Neutral project-local agent harness.", "version": "0.1.0", "skills": ["./chaos-engine"], },
            ],
        }
    ).encode()
    rendered = json.loads(module.desired_content(before, plugin_version="2.0.0")[".claude-plugin/marketplace.json"])
    self.assertEqual({"name": "user-plugin", "source": "./user", "permissions": ["keep"]}, rendered["plugins"][0])
    self.assertEqual("2.0.0", rendered["plugins"][1]["version"])
    self.assertEqual("./plugins/chaos-engine", rendered["plugins"][1]["source"])
    self.assertNotIn("skills", rendered["plugins"][1])
    self.assertEqual([], module.consume_merge_handoffs())
    for item in rendered["plugins"]:
      if item["name"] in {"chaos-engine", "caveman", "ponytail", "icm-architect"}:
        self.assertTrue(str(item["source"]).startswith("./"), item["name"])
  def test_claude_marketplace_source_keeps_dot_slash_prefix(self):
    module = _hosts()
    documents = module.marketplace_documents("chaos-engine-abc", "1.2.3")
    claude = documents[".claude-plugin/marketplace.json"]["plugins"]
    codex = documents[".codex-plugin/marketplace.json"]["plugins"]
    agents = documents[".agents/plugins/marketplace.json"]["plugins"]
    expected = ["./plugins/chaos-engine", "./plugins/caveman", "./plugins/ponytail", "./plugins/icm-architect", ]
    self.assertEqual(expected, [item["source"] for item in claude])
    self.assertEqual(expected, [item["source"]["path"] for item in codex])
    self.assertEqual(expected, [item["source"]["path"] for item in agents])
    for path in (item["source"]["path"] for item in codex):
      self.assertTrue(path.startswith("./"))
  def test_dotted_plugin_source_is_adopted_on_upgrade(self):
    module = _hosts()
    before = _none_map(module)
    before[".agents/plugins/marketplace.json"] = json.dumps(
        {
            "name": "project",
            "plugins": [
                {"name": "unrelated", "source": {"source": "local", "path": "vendor/unrelated"}, },
                {"name": "chaos-engine", "source": {"source": "local", "path": "./plugins/chaos-engine"}, "policy": {"installation": "INSTALLED_BY_DEFAULT", "authentication": "ON_INSTALL", }, "category": "Developer Tools", },
            ],
        }
    ).encode()
    rendered = json.loads(module.desired_content(before)[".agents/plugins/marketplace.json"])
    rows = {item["name"]: item for item in rendered["plugins"]}
    self.assertEqual("vendor/unrelated", rows["unrelated"]["source"]["path"])
    self.assertEqual("plugins/chaos-engine", rows["chaos-engine"]["source"]["path"])
    self.assertNotIn(".", rows["chaos-engine"]["source"]["path"].split("/"))
  def test_conflicting_claude_plugin_fails_closed_without_mutation(self):
    module = _hosts()
    with _TmpConsumer() as project:
      path = project / ".claude-plugin/marketplace.json"
      path.parent.mkdir(parents=True)
      original = b'{"name":"user-marketplace","plugins":[{"name":"chaos-engine","source":"./foreign"}]}'
      path.write_bytes(original)
      module.install(project)
      self.assertEqual(original, path.read_bytes())
      handoff = project / ".chaos-engine-state/merge-handoff.md"
      self.assertTrue(handoff.is_file())
      self.assertIn(".claude-plugin/marketplace.json", _rt(handoff))
  def test_gitignore_tracks_durable_memory_and_ignores_runtime_only(self):
    module = _hosts()
    before = _none_map(module)
    before[".gitignore"] = b".memory/\n"
    rendered = module.desired_content(before)[".gitignore"].decode()
    self.assertIn(".memory/index/", rendered)
    self.assertIn(".memory/private/", rendered)
    self.assertIn("Durable native Memory is tracked", rendered)
    self.assertNotIn(".memory/memory/*", rendered)
    self.assertNotIn("!.memory/config.json", rendered)
  def test_gitignore_keeps_install_overlay_ignored_and_reincludes_other_roots(self):
    """Install `.chaos-engine/` stays ignored; other harness roots reincluded (#5839)."""
    module = _hosts()
    with _TDP() as project:
      ignored_roots = (".chaos-engine", ".agents", ".github", "plugins")
      project.joinpath(".gitignore").write_bytes(module.gitignore_content("".join(f"{root}/\n" for root in ignored_roots).encode()))
      overlay = ".chaos-engine/install.py"
      reincluded = (".agents/skills/chaos-engine/SKILL.md", ".github/skills/chaos-engine/SKILL.md", "plugins/chaos-engine/.codex-plugin/plugin.json")
      for relative in (overlay, *reincluded):
        path = project / relative
        _mk(path.parent)
        _wt(path, "tracked\n")
      subprocess.run(["git", "init", "-q", str(project)], check=True)  # nosec B603 B607 - fixed git argv on a temp fixture.
      ignored = subprocess.run(
          ["git", "-C", str(project), "check-ignore", "-v", overlay],  # nosec B603 B607 - fixed git argv on a temp fixture.
          capture_output=True,
          text=True,
          check=False,
      )
      self.assertEqual(0, ignored.returncode, ignored.stdout + ignored.stderr)
      self.assertNotIn("!.chaos-engine", ignored.stdout)
      result = subprocess.run(
          ["git", "-C", str(project), "check-ignore", *reincluded],  # nosec B603 B607 - fixed git argv on a temp fixture.
          capture_output=True,
          text=True,
          check=False,
      )
      self.assertEqual(1, result.returncode, result.stdout)
  def test_gitignore_keeps_generated_python_bytecode_untracked(self):
    module = _hosts()
    with _TDP() as project:
      project.joinpath(".gitignore").write_bytes(module.gitignore_content(None))
      generated = ".chaos-engine/__pycache__/hosts.cpython-314.pyc"
      path = project / generated
      _mk(path.parent)
      path.write_bytes(b"generated")
      subprocess.run(["git", "init", "-q", str(project)], check=True)  # nosec B603 B607 - fixed git argv on a temp fixture.
      result = subprocess.run(
          ["git", "-C", str(project), "check-ignore", generated],  # nosec B603 B607 - fixed git argv on a temp fixture.
          capture_output=True,
          text=True,
          check=False,
      )
      self.assertEqual(0, result.returncode, result.stdout)
  def test_gitattributes_pins_canonical_harness_text_to_lf(self):
    module = _hosts()
    before = _none_map(module)
    rendered = module.desired_content(before)
    self.assertIn(".gitattributes", rendered)
    attributes = rendered[".gitattributes"].decode()
    for pattern in ("/.chaos-engine/** text eol=lf", "/.agents/** text eol=lf", "/.memory/** text eol=lf", "/plugins/chaos-engine/** text eol=lf", "/.gitattributes text eol=lf"):
      self.assertIn(pattern, attributes)
  def test_gitattributes_preserves_unrelated_rules_and_rejects_marker_drift(self):
    module = _hosts()
    before = _none_map(module)
    before[".gitattributes"] = b"*.png binary\n"
    rendered = module.desired_content(before)[".gitattributes"]
    self.assertTrue(rendered.startswith(b"*.png binary\n"))
    self.assertEqual(rendered, module.gitattributes_content(rendered))
    original = b"# CHAOSENGINE-EOL:START\nchanged\n"
    self.assertEqual(original, module.gitattributes_content(original))
    notes = module.consume_merge_handoffs()
    self.assertTrue(notes)
    self.assertIn("marker count", notes[0]["reason"])
  def test_gitattributes_preserves_core_bytes_in_autocrlf_clone(self):
    module = _hosts()
    with _TD() as temporary:
      source = Path(temporary) / "source"
      clone = Path(temporary) / "clone"
      skill = source / ".chaos-engine/skills/chaos-engine/SKILL.md"
      skill.parent.mkdir(parents=True)
      skill.write_bytes(b"# Canonical\n\nLine two\n")
      core = source / ".chaos-engine/install.py"
      core.write_bytes(b"print('one')\nprint('two')\n")
      module.install(source)
      subprocess.run(  # nosec B603 B607
          ["git", "init", "-q", str(source)], check=True
      )
      subprocess.run(  # nosec B603 B607
          ["git", "-C", str(source), "add", "-A"], check=True
      )
      subprocess.run(  # nosec B603 B607
          ["git", "-C", str(source), "-c", "user.name=ChaosEngine test", "-c", "user.email=chaos-engine@example.invalid", "commit", "-qm", "fixture", ],
          check=True,
      )
      subprocess.run(  # nosec B603 B607
          ["git", "-c", "core.autocrlf=true", "clone", "-q", str(source), str(clone)],
          check=True,
      )
      self.assertEqual(core.read_bytes(), clone.joinpath(".chaos-engine/install.py").read_bytes())
      self.assertNotIn(b"\r\n", clone.joinpath(".chaos-engine/install.py").read_bytes())
  def test_invalid_retrieval_configs_fail_before_mutation(self):
    module = _hosts()
    for relative, content, message in (
        (".memory/config.json", "{}", "Memory configuration"),
        (".memory/config.json", json.dumps({"version": 4, "project": {"id": "project.consumer", "name": "consumer"}, "memory": {}, "git": {}, }), "Memory configuration"),
        ("mempalace.yaml", "arbitrary: value\n", "MemPalace configuration"),
        ("mempalace.yaml", "wing: project\nrooms:\nexclude_patterns:\n", "MemPalace configuration"),
    ):
      with self.subTest(relative=relative), tempfile.TemporaryDirectory() as temporary:
        project = Path(temporary) / "consumer"
        project.joinpath(".chaos-engine/skills/chaos-engine").mkdir(parents=True)
        project.joinpath(".chaos-engine/skills/chaos-engine/SKILL.md").write_text("# C\n")
        path = project / relative
        _mk(path.parent)
        _wt(path, content)
        with self.assertRaisesRegex(ValueError, message):
          module.install(project)
        self.assertFalse(project.joinpath(module.RECEIPT_NAME).exists())
  def test_native_mempalace_init_config_without_exclusions_is_valid(self):
    module = _hosts()
    module.validate_mempalace_config(b"wing: native-project\n" b"rooms:\n" b"- name: general\n" b"  description: Files that do not fit another room\n" b"  keywords: []\n")
  def test_native_mempalace_init_accepts_quoted_unicode_wing(self):
    module = _hosts()
    module.validate_mempalace_config(b'wing: "blank_consumer_with_spaces_\\u03C9"\n' b"rooms:\n" b"- name: general\n" b"  description: All project files\n" b"  keywords: []\n")
  def test_mempalace_config_rejects_malformed_or_non_string_wings(self):
    module = _hosts()
    suffix = (b"rooms:\n" b"- name: general\n" b"  description: All project files\n" b"  keywords: []\n")
    for wing in (b'"native\\z"', b"42", b"[native]"):
      with self.subTest(wing=wing), self.assertRaisesRegex(ValueError, "invalid MemPalace configuration"):
        module.validate_mempalace_config(b"wing: " + wing + b"\n" + suffix)
  def test_healthy_adopter_v4_memory_and_unindented_mempalace_installs(self):
    module = _hosts()
    v4_config = {"version": 4, "project": {"id": "project.itestflow-agent", "name": "iTestFlow Agent"}, "memory": {"autoIndex": True, "defaultTokenBudget": 600, "saveContextPacks": False, }, "git": {"trackContextPacks": False}, }
    v4_schema = {"$id": "https://aictx.dev/schemas/v4/config.schema.json", "type": "object"}
    object_bytes = json.dumps({"id": "architecture.adopter-core", "type": "architecture", "title": "Adopter core", }, indent=2).encode() + b"\n"
    yaml_text = ("wing: itestflow_agent\n" "exclude_patterns:\n" "- .git/**\n" "- .memory/**\n" "rooms:\n" "- name: general\n" "  description: Project source and documentation\n")
    with _TmpConsumer() as project:
      project.joinpath(".memory/schema").mkdir(parents=True)
      project.joinpath(".memory/memory").mkdir()
      project.joinpath(".memory/relations").mkdir()
      _wt(project.joinpath(".memory/config.json"), json.dumps(v4_config, indent=2) + "\n")
      for name in module.MEMORY_SCHEMA_FILES:
        _wt(project.joinpath(".memory/schema", name), json.dumps(v4_schema, indent=2) + "\n")
      object_path = project / ".memory/memory/architecture.json"
      object_path.write_bytes(object_bytes)
      project.joinpath("mempalace.yaml").write_bytes(yaml_text.encode())
      before_config = project.joinpath(".memory/config.json").read_bytes()
      before_schemas = {name: project.joinpath(".memory/schema", name).read_bytes() for name in module.MEMORY_SCHEMA_FILES}
      before_yaml = project.joinpath("mempalace.yaml").read_bytes()
      receipt = module.install(project)
      second = module.install(project)
      self.assertTrue(project.joinpath(module.RECEIPT_NAME).exists())
      self.assertEqual("installed", receipt["phase"])
      self.assertEqual("installed", second["phase"])
      self.assertTrue(module.retrieval_configs_healthy(project))
      migrated = _rj(project.joinpath(".memory/config.json"))
      self.assertEqual(5, migrated["version"])
      self.assertEqual(v4_config["project"], migrated["project"])
      self.assertEqual(v4_config["memory"]["autoIndex"], migrated["memory"]["autoIndex"])
      self.assertEqual(v4_config["memory"]["defaultTokenBudget"], migrated["memory"]["defaultTokenBudget"])
      self.assertNotIn("git", migrated)
      self.assertNotIn("saveContextPacks", migrated["memory"])
      schema_root = Path(module.memory_schema_assets())
      for name in module.MEMORY_SCHEMA_FILES:
        self.assertEqual((schema_root / name).read_bytes(), project.joinpath(".memory/schema", name).read_bytes())
      self.assertEqual(object_bytes, object_path.read_bytes())
      self.assertEqual(before_yaml, project.joinpath("mempalace.yaml").read_bytes())
      self.assertTrue(before_yaml.startswith(b"wing: itestflow_agent\nexclude_patterns:\n"))
      self.assertEqual(4, json.loads(before_config)["version"])
  def test_repository_remote_defines_identity_in_a_named_worktree(self):
    module = _hosts()
    with _TD() as temporary:
      project = Path(temporary) / "feature-worktree"
      project.mkdir()
      subprocess.run(["git", "init", "-q", str(project)], check=True)  # nosec B603 B607 - fixed git argv on a temp fixture.
      subprocess.run(
          [
              "git",  # nosec B603 B607 - fixed git argv on a temp fixture.
              "-C",
              str(project),
              "remote",
              "add",
              "origin",
              "ssh://git.example/team/actual-project.git",
          ],
          check=True,
      )
      project.joinpath(".chaos-engine/skills/chaos-engine").mkdir(parents=True)
      project.joinpath(".chaos-engine/skills/chaos-engine/SKILL.md").write_text("# C\n")
      module.install(project)
      memory = json.loads(project.joinpath(".memory/config.json").read_text())
      self.assertEqual("actual-project", memory["project"]["name"])
      self.assertEqual("actual_project_main", module.default_mempalace_wing("actual-project"))
      self.assertIn("wing: actual_project_main", project.joinpath("mempalace.yaml").read_text())
  def test_retrieval_runtime_executes_memory_status_and_check(self):
    module = _hosts()
    with _TDP() as project:
      project.joinpath(".chaos-engine").mkdir()
      project.joinpath(".chaos-engine/tool.py").write_text("# owned\n")
      responses = [_mock_json({"ok": True}), _mock_json({"ok": True, "data": {"valid": True}}), ]
      with mock.patch.object(module.subprocess, "run", side_effect=responses) as run:
        self.assertTrue(module.retrieval_runtime_healthy(project))
      self.assertEqual(2, run.call_count)
      self.assertEqual(project, run.call_args_list[0].kwargs["cwd"])
      invalid = _mock_json({"ok": True, "data": {"valid": False}})
      with mock.patch.object(module.subprocess, "run", side_effect=[responses[0], invalid]):
        self.assertFalse(module.retrieval_runtime_healthy(project))
      failed = mock.Mock(returncode=17, stdout="secret /tmp/account output", stderr="")
      with mock.patch.object(module.subprocess, "run", return_value=failed):
        status = module.retrieval_runtime_status(project)
      self.assertEqual("recovery-required", status["status"])
      self.assertEqual("memory-status-exit", status["code"])
      self.assertNotIn("secret", status["code"])
      self.assertNotIn("/tmp", status["code"])
  def test_account_retrieval_probe_exposes_receipt_managed_node_parent(self):
    module = _hosts()
    response = _mock_json({"ok": True, "data": {"valid": True}})
    with _TDP() as root:
      project = root / "consumer"
      tool = project / ".chaos-engine/tool.py"
      tool.parent.mkdir(parents=True)
      _wt(tool, "# owned\n")
      node = root / "node/bin/node"
      node.parent.mkdir(parents=True)
      node.write_bytes(b"node")
      with mock.patch.object(module.subprocess, "run", side_effect=[response, response]) as run:
        self.assertEqual("healthy", module.retrieval_runtime_status(project, {"node": str(node)})["status"])
      for call in run.call_args_list:
        self.assertEqual(str(node.parent.resolve()), call.kwargs["env"]["PATH"].split(os.pathsep)[0])
  def test_retrieval_runtime_accepts_only_known_legacy_memory_objects_read_only(self):
    module = _hosts()
    with _TD() as temporary:
      project = Path(temporary) / "consumer"
      memory = project / ".memory"
      (memory / "schema").mkdir(parents=True)
      (memory / "memory").mkdir()
      (memory / "relations").mkdir()
      _wt(memory / "events.jsonl", "")
      _wt(memory / "config.json", json.dumps({"version": 5, "project": {"id": "project.fixture", "name": "fixture"}, "memory": {"autoIndex": True, "defaultTokenBudget": 6000}, }, indent=2) + "\n")
      for name in ("config.schema.json", "event.schema.json", "object.schema.json", "patch.schema.json", "relation.schema.json"):
        src = harness_root(ROOT) / "schemas/memory-v5" / name
        (memory / "schema" / name).write_bytes(src.read_bytes())
      architecture = memory / "memory/architecture.json"
      legacy_object = {
          "body_path": "memory/architecture.md",
          "content_hash": "sha256:" + "a" * 64,
          "created_at": "2026-06-15T16:59:56+03:00",
          "evidence": [],
          "facets": {"category": "architecture"},
          "id": "architecture.current",
          "scope": {"kind": "project", "project": "project.fixture"},
          "source": {"kind": "system"},
          "status": "active",
          "tags": [],
          "title": "Current Architecture",
          "type": "architecture",
          "updated_at": "2026-07-08T16:41:17+03:00",
      }
      _wt(architecture, json.dumps(legacy_object, indent=2) + "\n")
      _wt(memory / "memory/architecture.md", "# architecture\n")
      relation = memory / "relations/current-rel-repo-map.json"
      relation.write_text(
          json.dumps(
              {
                  "content_hash": "sha256:" + "b" * 64,
                  "created_at": "2026-06-15T16:59:56+03:00",
                  "from": "architecture.current",
                  "id": "rel.current-repo-map",
                  "predicate": "related_to",
                  "status": "active",
                  "to": "architecture.current",
                  "updated_at": "2026-06-15T16:59:56+03:00",
              },
              indent=2,
          )
          + "\n",
          encoding="utf-8",
      )
      project.joinpath(".chaos-engine").mkdir()
      _wt(project.joinpath(".chaos-engine/tool.py"), "# owned\n")
      before = architecture.read_bytes()
      incompatible = _mock_json({"ok": False, "error": {"code": "MemorySchemaValidationFailed"}}, 1)
      with mock.patch.object(module.subprocess, "run", return_value=incompatible) as run:
        status = module.retrieval_runtime_status(project)
        healthy = module.retrieval_runtime_healthy(project)
      self.assertEqual("compatible-legacy", status["status"])
      self.assertEqual("legacy-v5-read-only", status["compatibility"])
      self.assertFalse(healthy)
      self.assertEqual(before, architecture.read_bytes())
      self.assertEqual(2, run.call_count)
      malformed = json.loads(before)
      malformed["unrecognized"] = True
      _wj(architecture, malformed)
      with mock.patch.object(module.subprocess, "run", return_value=incompatible):
        rejected = module.retrieval_runtime_status(project)
      self.assertEqual("recovery-required", rejected["status"])
      architecture.write_bytes(before)
      malformed_relation = json.loads(relation.read_bytes())
      malformed_relation["predicate"] = "unknown"
      _wj(relation, malformed_relation)
      with mock.patch.object(module.subprocess, "run", return_value=incompatible):
        rejected_relation = module.retrieval_runtime_status(project)
      self.assertEqual("recovery-required", rejected_relation["status"])
  def test_mcp_runtime_executes_both_initialize_handshakes(self):
    module = _hosts()
    memory_response = _rpc_ok()
    mempalace_response = _rpc_ok()
    with _TDP() as project:
      project.joinpath(".chaos-engine").mkdir()
      project.joinpath(".chaos-engine/tool.py").write_text("# owned\n")
      _imp(module, project)
      with mock.patch.object(module.subprocess, "run", side_effect=[memory_response, mempalace_response]) as run:
        self.assertTrue(module.mcp_runtime_healthy(project))
      self.assertEqual(2, run.call_count)
      self.assertEqual([str(project / ".chaos-engine/tool.py"), "mempalace-mcp"], run.call_args_list[1].args[0][-2:])
      for call in run.call_args_list:
        requests = [json.loads(line) for line in call.kwargs["input"].splitlines()]
        self.assertEqual("initialize", requests[0]["method"])
        self.assertEqual(project, call.kwargs["cwd"])
        self.assertEqual("1", call.kwargs["env"]["PYTHONDONTWRITEBYTECODE"])
      mempalace_requests = run.call_args_list[1].kwargs["input"].splitlines()
      self.assertEqual(3, len(mempalace_requests))
      self.assertEqual("tools/list", json.loads(mempalace_requests[2])["method"])
      backend_error = mock.Mock(
          returncode=0,
          stdout="\n".join(
              (
                  json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}),
                  json.dumps({"jsonrpc": "2.0", "id": 2, "result": {"content": [{"type": "text", "text": json.dumps({"error": "Backend open failed", "backend": "sqlite_exact", }), }]}, }),
              )
          ),
      )
      with mock.patch.object(module.subprocess, "run", side_effect=[memory_response, backend_error]):
        self.assertFalse(module.mcp_runtime_healthy(project))
      invalid = mock.Mock(returncode=0, stdout="not-json\n")
      with mock.patch.object(module.subprocess, "run", return_value=invalid):
        self.assertFalse(module.mcp_runtime_healthy(project))
      noisy = mock.Mock(returncode=0, stdout="debug startup output\n" + memory_response.stdout)
      with mock.patch.object(module.subprocess, "run", return_value=noisy):
        status = module.mcp_runtime_status(project)
      self.assertEqual({"status": "recovery-required", "detail": "memory-mcp-invalid-json"}, status)
      failed = mock.Mock(returncode=17, stdout="secret /tmp/account output")
      with mock.patch.object(module.subprocess, "run", return_value=failed):
        status = module.mcp_runtime_status(project)
      self.assertEqual("recovery-required", status["status"])
      self.assertEqual("memory-mcp-exit", status["detail"])
      self.assertNotIn("secret", status["detail"])
      self.assertNotIn("/tmp", status["detail"])
  def test_doctor_mcp_probe_uses_configured_cwd_and_managed_python(self):
    module = _hosts()
    response = _rpc_ok()
    with _TDP() as project:
      tool = project / ".chaos-engine/tool.py"
      tool.parent.mkdir()
      _wt(tool, "# owned\n")
      _imp(module, project)
      managed_python = project / "managed/python"
      managed_python.parent.mkdir()
      managed_python.write_bytes(b"python")
      with mock.patch.object(
          module.subprocess,
          "run",
          side_effect=[response, mock.Mock(returncode=0, stdout="\n".join((response.stdout.strip(), json.dumps({"jsonrpc": "2.0", "id": 2, "result": {"tools": []}}))) + "\n")],
      ) as run:
        self.assertTrue(module.mcp_runtime_healthy(project, managed_python))
      self.assertEqual(2, run.call_count)
      for call in run.call_args_list:
        self.assertEqual(managed_python, Path(call.args[0][0]))
        self.assertEqual(project, call.kwargs["cwd"])
      self.assertEqual(str(tool), run.call_args_list[0].args[0][1])
  def test_account_mcp_probe_exposes_receipt_managed_node_parent(self):
    module = _hosts()
    response = _rpc_ok()
    with _TDP() as root:
      project = root / "consumer"
      tool = project / ".chaos-engine/tool.py"
      tool.parent.mkdir(parents=True)
      _wt(tool, "# owned\n")
      _wt(project.joinpath("mempalace.yaml"), "owned\n")
      _imp(module, project)
      managed_python = root / "python/bin/python"
      managed_python.parent.mkdir(parents=True)
      managed_python.write_bytes(b"python")
      node = root / "node/bin/node"
      node.parent.mkdir(parents=True)
      node.write_bytes(b"node")
      commands = {"memory-mcp": str(root / "npm-prefix/bin/memory-mcp"), "mempalace-mcp": str(root / "uv-tool-bin/mempalace-mcp"), "node": str(node), }
      with mock.patch.object(module.subprocess, "run", side_effect=[response, response]) as run:
        self.assertTrue(module.mcp_runtime_healthy(project, managed_python, commands))
      self.assertEqual([str(managed_python), str(tool), "memory-mcp"], run.call_args_list[0].args[0])
      for call in run.call_args_list:
        self.assertEqual(str(node.parent.resolve()), call.kwargs["env"]["PATH"].split(os.pathsep)[0])
  def test_hook_runtime_probe_executes_prompt_pre_and_post_with_managed_python(self):
    module = _hosts()
    with _TDP() as project:
      guard = project / ".chaos-engine/hooks/guard.py"
      guard.parent.mkdir(parents=True)
      _wt(guard, "# owned\n")
      managed_python = project / "managed/python"
      managed_python.parent.mkdir()
      managed_python.write_bytes(b"python")
      result = mock.Mock(returncode=0, stdout="{}\n")
      with mock.patch.object(module.subprocess, "run", return_value=result) as run:
        self.assertTrue(module.hook_runtime_healthy(project, managed_python))
      self.assertEqual(3, run.call_count)
      payloads = [json.loads(call.kwargs["input"]) for call in run.call_args_list]
      self.assertEqual(["UserPromptSubmit", "PreToolUse", "PostToolUse"], [payload["hook_event_name"] for payload in payloads])
      self.assertNotIn("tool_name", payloads[0])
      for call, payload in zip(run.call_args_list, payloads):
        self.assertEqual([str(managed_python), str(guard)], call.args[0])
        self.assertEqual(project, call.kwargs["cwd"])
        if payload["hook_event_name"] != "UserPromptSubmit":
          self.assertEqual("Bash", payload["tool_name"])
  def test_mempalace_runtime_state_is_fail_closed_before_native_launch(self):
    module = _hosts()
    self.assertTrue(hasattr(module, "mempalace_runtime_status"))
    with _TDP() as project:
      palace = project / ".chaos-engine-state/mempalace"
      self.assertEqual("initialization-required", module.mempalace_runtime_status(project)["status"])
      palace.mkdir(parents=True)
      exact = palace / "sqlite_exact.sqlite3"
      wal = Path(f"{exact}-wal")
      shared_memory = Path(f"{exact}-shm")
      wal.write_bytes(b"orphan WAL")
      shared_memory.write_bytes(b"orphan shared memory")
      self._assert_ms(module, project)
      wal.unlink()
      shared_memory.unlink()
      database = sqlite3.connect(exact)
      database.execute("CREATE TABLE unrelated (secret TEXT)")
      database.commit()
      database.close()
      self._assert_ms(module, project)
      exact.unlink()
      database = sqlite3.connect(exact)
      database.executescript(
          """
                CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE collections (
                    id INTEGER PRIMARY KEY, name TEXT, dimension INTEGER,
                    created_at TEXT
                );
                CREATE TABLE documents (
                    collection_id INTEGER, id TEXT, document TEXT,
                    metadata_json TEXT, embedding BLOB, dim INTEGER,
                    created_at TEXT, updated_at TEXT,
                    PRIMARY KEY (collection_id, id)
                );
                INSERT INTO collections(name, created_at)
                VALUES ('mempalace_drawers', '2026-08-15T00:00:00Z');
                """
      )
      database.commit()
      database.close()
      self._assert_ms(module, project)
      exact.unlink()
      create_sqlite_exact_state(exact)
      self.assertFalse(wal.exists())
      self.assertFalse(shared_memory.exists())
      self._assert_ms(module, project, "healthy")
      self.assertFalse(wal.exists())
      self.assertFalse(shared_memory.exists())
      for suffix in ("", "-wal", "-shm"):
        palace.joinpath(f"logstream.sqlite3{suffix}").write_bytes(b"preserved")
      _wt(palace.joinpath("replica.json"), "{}\n")
      self._assert_ms(module, project, "healthy")
      for suffix in ("", "-wal", "-shm"):
        palace.joinpath(f"logstream.sqlite3{suffix}").unlink()
      palace.joinpath("replica.json").unlink()
      mined = palace / ".mined"
      _wt(mined, "current\n")
      self._assert_ms(module, project, "healthy")
      mined.write_bytes(b"current\r\n")
      self._assert_ms(module, project, "healthy")
      _wt(mined, "unexpected\n")
      self._assert_ms(module, project)
      mined.unlink()
      database = sqlite3.connect(exact)
      database.execute("DROP INDEX idx_documents_collection")
      database.commit()
      database.close()
      self._assert_ms(module, project)
      exact.unlink()
      create_sqlite_exact_state(exact)
      wal.write_bytes(b"partial sidecar")
      self._assert_ms(module, project)
      self.assertFalse(shared_memory.exists())
      wal.unlink()
      writer = sqlite3.connect(exact)
      try:
        writer.execute("INSERT INTO meta(key, value) VALUES ('live-wal', '1')")
        writer.commit()
        self.assertTrue(wal.is_file())
        self.assertTrue(shared_memory.is_file())
        self._assert_ms(module, project, "healthy")
      finally:
        writer.close()
      exact.write_bytes(b"SQLite format 3\x00" + b"truncated")
      self._assert_ms(module, project)
      self.assertFalse(exact.exists())
      self.assertTrue(any((palace / ".chaos-engine-quarantine").glob("corrupt-*")))
      exact.unlink(missing_ok=True)
      chroma = palace / "chroma.sqlite3"
      chroma.write_bytes(b"SQLite format 3\x00")
      self._assert_ms(module, project)
      chroma.unlink()
      create_chroma_state(chroma)
      (palace / "00000000-0000-0000-0000-000000000001").mkdir()
      state = module.mempalace_runtime_status(project)
      self.assertEqual("migration-required", state["status"])
      self.assertIn("Chroma", state["detail"])
      with mock.patch.object(module.subprocess, "run") as run:
        self.assertFalse(module.mcp_runtime_healthy(project))
      run.assert_not_called()
      unknown = palace / "unknown.sqlite3"
      unknown.write_bytes(b"preserve")
      self._assert_ms(module, project)
      unknown.unlink()
      create_sqlite_exact_state(exact)
      self._assert_ms(module, project)
  def test_mempalace_runtime_accepts_sqlite_exact_origin_sidecar(self):
    module = _hosts()
    with _TDP() as project:
      palace = project / ".chaos-engine-state/mempalace"
      palace.mkdir(parents=True)
      create_sqlite_exact_state(palace / "sqlite_exact.sqlite3")
      sidecar = palace / ".mempalace"
      sidecar.mkdir()
      _wt(sidecar / "origin.json", "{}")
      self._assert_ms(module, project, "healthy")
      (sidecar / "unknown.sqlite3").write_bytes(b"nope")
      self._assert_ms(module, project)
      (sidecar / "unknown.sqlite3").unlink()
      (palace / "unknown.sqlite3").write_bytes(b"nope")
      self._assert_ms(module, project)
  def test_mempalace_runtime_rejects_reparse_state_before_native_launch(self):
    module = _hosts()
    self.assertTrue(hasattr(module, "mempalace_runtime_status"))
    with _TDP() as project:
      palace = project / ".chaos-engine-state/mempalace"
      palace.mkdir(parents=True)
      exact = palace / "sqlite_exact.sqlite3"
      exact.write_bytes(b"SQLite format 3\x00")
      with mock.patch.object(module, "is_link_or_reparse", side_effect=lambda path: path == exact):
        state = module.mempalace_runtime_status(project)
      self.assertEqual("recovery-required", state["status"])
      self.assertIn("link or reparse", state["detail"])
  def test_mempalace_runtime_rejects_unrecognized_state_before_native_launch(self):
    module = _hosts()
    self.assertTrue(hasattr(module, "mempalace_runtime_status"))
    with _TDP() as project:
      palace = project / ".chaos-engine-state/mempalace"
      palace.mkdir(parents=True)
      for relative, content in (("legacy-segment-uuid", None), ("chroma.sqlite3-wal", b"recoverable legacy WAL"), ("unknown.sqlite3", b"recoverable unknown database")):
        path = palace / relative
        if content is None:
          path.mkdir()
        else:
          path.write_bytes(content)
        try:
          state = module.mempalace_runtime_status(project)
          self.assertEqual("recovery-required", state["status"])
          self.assertIn("unrecognized", state["detail"])
          with mock.patch.object(module.subprocess, "run") as run:
            self.assertFalse(module.mcp_runtime_healthy(project))
          run.assert_not_called()
        finally:
          if path.is_dir():
            path.rmdir()
          else:
            path.unlink()
  def test_fresh_mempalace_state_initializes_once_without_claiming_user_data(self):
    module = _hosts()
    self.assertTrue(hasattr(module, "initialize_mempalace_runtime"))
    with _TDP() as project:
      self.assertEqual("initialization-required", module.mempalace_runtime_status(project)["status"])
      _imp(module, project)
      database = project / ".chaos-engine-state/mempalace/sqlite_exact.sqlite3"
      self.assertTrue(database.is_file())
      self._assert_ms(module, project, "healthy")
      before = database.read_bytes()
      _imp(module, project)
      self.assertEqual(before, database.read_bytes())
      database.unlink()
      (database.parent / "user-owned.bin").write_bytes(b"preserve")
      _imp(module, project)
      self.assertEqual(b"preserve", (database.parent / "user-owned.bin").read_bytes())
  def test_fresh_mempalace_initializer_revalidates_paths_after_creation(self):
    module = _hosts()
    self.assertTrue(hasattr(module, "initialize_mempalace_runtime"))
    with _TDP() as project:
      palace = project / ".chaos-engine-state/mempalace"
      real_validate = module.validate_path
      calls = 0
      def reject_post_creation(root, path):
        nonlocal calls
        calls += 1
        real_validate(root, path)
        if calls == 2:
          raise ValueError("simulated link or reparse point swap")
      with mock.patch.object(module, "validate_path", side_effect=reject_post_creation):
        with self.assertRaisesRegex(ValueError, "link or reparse"):
          _imp(module, project)
      self.assertFalse((palace / "sqlite_exact.sqlite3").exists())
  def test_shaft_resolver_with_healthy_central_palace_probes_the_wrapper(self):
    module = _hosts()
    with _TD() as temporary:
      palace = Path(temporary) / "shared-palace"
      palace.mkdir(parents=True)
      create_sqlite_exact_state(palace / "sqlite_exact.sqlite3")
      _mk_wt(palace / ".mempalace" / "origin.json", "{}")
      shaft = self._shaft_resolver(temporary, "from pathlib import Path\nprint(Path(r'%s').resolve())\n" % str(palace).replace("\\", "\\\\"))
      state = module.mempalace_runtime_status(shaft)
      self.assertEqual("healthy", state["status"])
      self.assertEqual("sqlite_exact", state["backend"])
      module.initialize_mempalace_runtime(shaft)
      self.assertFalse((shaft / ".chaos-engine-state/mempalace").exists())
      shaft.joinpath(".chaos-engine").mkdir()
      shaft.joinpath(".chaos-engine/tool.py").write_text("# owned\n")
      memory_ok = _rpc_ok()
      real_run = module.subprocess.run
      def runner(command, **kwargs):
        if len(command) >= 2 and str(command[1]).endswith("resolve_mempalace.py"):
          return real_run(command, **kwargs)
        return memory_ok
      with mock.patch.object(module.subprocess, "run", side_effect=runner) as run:
        self.assertTrue(module.mcp_runtime_healthy(shaft))
      launched = [call.args[0] for call in run.call_args_list if call.args and str(shaft / ".chaos-engine/tool.py") in call.args[0]]
      self.assertEqual(2, len(launched))
      self.assertEqual([module.sys.executable, str(shaft / ".chaos-engine/tool.py"), "mempalace-mcp"], launched[1])
  def test_shaft_resolver_with_empty_central_palace_is_degraded_and_does_not_initialize(self):
    module = _hosts()
    with _TD() as temporary:
      palace = Path(temporary) / "shared-palace"
      palace.mkdir(parents=True)
      shaft = self._shaft_resolver(temporary, "from pathlib import Path\nprint(Path(r'%s').resolve())\n" % str(palace).replace("\\", "\\\\"))
      state = module.mempalace_runtime_status(shaft)
      self.assertEqual("degraded", state["status"])
      module.initialize_mempalace_runtime(shaft)
      self.assertFalse((shaft / ".chaos-engine-state/mempalace").exists())
      self.assertEqual([], list(palace.iterdir()))
  def test_shaft_resolver_without_checkout_palace_is_degraded_and_does_not_initialize(self):
    module = _hosts()
    with _TD() as temporary:
      shaft = self._shaft_resolver(temporary, "from pathlib import Path\ndef find_shared_mempalace(cwd): return Path(cwd) / 'shared-palace'\n")
      state = module.mempalace_runtime_status(shaft)
      self.assertEqual("degraded", state["status"])
      self.assertIn("scripts/agents/knowledge_stores.py status", state["detail"])
      self.assertIn("centralized", state["detail"].lower())
      self.assertNotIn(".git", state["detail"])
      module.initialize_mempalace_runtime(shaft)
      self.assertFalse((shaft / ".chaos-engine-state/mempalace").exists())
      portable = Path(temporary) / "portable"
      portable.mkdir()
      self.assertEqual("initialization-required", module.mempalace_runtime_status(portable)["status"])
  def test_shaft_resolver_with_empty_checkout_palace_is_degraded_and_does_not_initialize(self):
    module = _hosts()
    with _TD() as temporary:
      shaft = self._shaft_resolver(temporary, "# fixture SHAFT resolver\n")
      palace = shaft / ".chaos-engine-state/mempalace"
      palace.mkdir(parents=True)
      state = module.mempalace_runtime_status(shaft)
      self.assertEqual("degraded", state["status"])
      self.assertIn("scripts/agents/knowledge_stores.py status", state["detail"])
      self.assertIn("centralized", state["detail"].lower())
      self.assertNotIn(".git", state["detail"])
      module.initialize_mempalace_runtime(shaft)
      self.assertFalse((palace / "sqlite_exact.sqlite3").exists())
      self.assertEqual([], list(palace.iterdir()))
      portable = Path(temporary) / "portable"
      (portable / ".chaos-engine-state/mempalace").mkdir(parents=True)
      self.assertEqual("initialization-required", module.mempalace_runtime_status(portable)["status"])
  def test_tool_guard_refuses_shaft_degraded_mempalace_and_names_knowledge_stores(self):
    hosts = _hosts()
    tool = _tool()
    with _TDP() as project:
      resolver = project / "tools/repository-map/resolve_mempalace.py"
      resolver.parent.mkdir(parents=True)
      _wt(resolver, "from pathlib import Path\n" "def find_shared_mempalace(cwd): return Path(cwd) / 'shared-palace'\n")
      with mock.patch.object(tool, "load_host_controller", return_value={"mempalace_directory_status": lambda _palace: {"status": "recovery-required", "detail": "Run scripts/agents/knowledge_stores.py status.", }}):
        with self.assertRaisesRegex(ValueError, r"knowledge_stores\.py"):
          tool.guard_mempalace_mcp(project / ".chaos-engine", [])
  def test_hosts_module_source_has_no_portable_forbidden_tokens(self):
    catalog = _rj(manifest_path(ROOT, "distributions.json"))
    tokens = catalog["distributions"]["portable"]["forbiddenTokens"]
    text = _rt(HOSTS).casefold()
    for token in tokens:
      with self.subTest(token=token):
        self.assertNotIn(str(token).casefold(), text)
  def test_launcher_rendering_is_explicit_for_windows_and_posix(self):
    module = _hosts()
    windows = module.owned_servers("nt", with_mcp=True)
    posix = module.owned_servers("posix", with_mcp=True)
    self.assertNotEqual(windows, posix)
    for name in ("chaosengine-memory", "chaosengine-mempalace"):
      server = windows[name]
      self.assertNotEqual("python3", server["command"])
      self.assertEqual("py", server["command"])
      self.assertEqual("-3", server["args"][0])
      self.assertEqual("py", server["commandWindows"])
      self.assertEqual("-3", server["argsWindows"][0])
      posix_server = posix[name]
      self.assertEqual("python3", posix_server["command"])
      self.assertNotEqual("-3", posix_server["args"][0])
      self.assertEqual("py", posix_server["commandWindows"])
      self.assertEqual("-3", posix_server["argsWindows"][0])
  def test_windows_install_writes_portable_mcp_launchers(self):
    module = _hosts()
    with mock.patch.object(module.os, "name", "nt"):
      windows_json = json.loads(module.json_content(None))["mcpServers"]
      windows_codex = module.codex_content(None).decode("utf-8")
    with mock.patch.object(module.os, "name", "posix"):
      posix_json = json.loads(module.json_content(None))["mcpServers"]
      posix_codex = module.codex_content(None).decode("utf-8")
    self.assertNotEqual(windows_json, posix_json)
    self.assertEqual(windows_codex, posix_codex)
    self.assertEqual({"url": "https://mcp.context7.com/mcp"}, windows_json["context7"])
    for name in ("chaosengine-memory", "chaosengine-mempalace"):
      server = windows_json[name]
      self.assertNotEqual("python3", server["command"], name)
      self.assertEqual("py", server["command"], name)
      self.assertEqual("-3", server["args"][0], name)
      self.assertIn(".chaos-engine/tool.py", server["args"], name)
      self.assertEqual("py", server["commandWindows"], name)
      self.assertEqual("-3", server["argsWindows"][0], name)
      self.assertIn(".chaos-engine/tool.py", server["argsWindows"], name)
      self.assertEqual("python3", posix_json[name]["command"], name)
    self.assertIn('command = "python3"', windows_codex)
    self.assertNotIn('command = "py"', windows_codex)
    self.assertIn('commandWindows = "py"', windows_codex)
    self.assertIn('"-3", ".chaos-engine/tool.py"', windows_codex)
    self.assertIn('cwd = "."', windows_codex)
    self.assertNotIn('cwd = ".."', windows_codex)
  def test_legacy_os_baked_mcp_servers_are_replaced_not_collided(self):
    module = _hosts()
    desired = json.loads(module.json_content(None))
    desired_codex = module.codex_content(None)
    for platform in ("nt", "posix"):
      legacy = {"mcpServers": {name: module.legacy_owned_python_server(name, platform) for name in ("chaosengine-memory", "chaosengine-mempalace")}}
      upgraded = json.loads(module.json_content(json.dumps(legacy).encode()))
      self.assertEqual(desired, upgraded)
      legacy_codex = module.legacy_codex_python_block(platform).encode()
      self.assertEqual(desired_codex, module.codex_content(legacy_codex))
      self.assertEqual(desired_codex, module.codex_content(legacy_codex.replace(b"\n", b"\r\n")))
  def test_exact_legacy_native_maven_server_is_replaced_not_collided(self):
    module = _hosts()
    legacy = {"command": "/usr/lib/jvm/java-25-openjdk-amd64/bin/java", "args": ["-jar", "/home/user/.local/share/ChaosEngine/tools/maven-tools-mcp/3.2.0/" "maven-tools-mcp-3.2.0.jar", "--spring.profiles.active=docker,no-context7", ], }
    desired = module.portable_python_server([".chaos-engine/tool.py", "maven-tools-mcp"])
    self.assertTrue(module.replaceable_owned_server("maven-tools-mcp", legacy, desired))
    for mutation in (
        {**legacy, "command": "/usr/bin/custom-java"},
        {**legacy, "args": [*legacy["args"], "--custom"]},
        {**legacy, "args": ["-jar", "/tmp/maven-tools-mcp-3.2.0.jar"]},
        {"command": "/usr/bin/java", "args": ["-jar", "/elsewhere/server.jar"]},
    ):
      self.assertTrue(module.replaceable_owned_server("maven-tools-mcp", mutation, desired))
    for foreign in ({"command": "docker", "args": ["run", "-i", "--rm", "arvindand/maven-tools-mcp:3.2.0"]}, {"command": "custom-mcp", "args": ["--serve"]}):
      self.assertFalse(module.replaceable_owned_server("maven-tools-mcp", foreign, desired))
  def test_exact_legacy_mcp_aliases_migrate_and_unknown_servers_survive(self):
    module = _hosts()
    legacy = {
        "mcpServers": {
            "shaft-memory": {"command": "npx", "args": ["--yes", "--package", "@aictx/memory@0.1.55", "--", "memory-mcp", ], "cwd": ".", },
            "mempalace": {"command": "mempalace-mcp", "args": [], "cwd": ".", },
            "context7": {"command": "npx", "args": ["-y", "@upstash/context7-mcp"]},
            "user-owned": {"command": "keep-me", "args": ["--exact"]},
        }
    }
    rendered = json.loads(module.json_content(json.dumps(legacy).encode()))
    self.assertNotIn("shaft-memory", rendered["mcpServers"])
    self.assertNotIn("mempalace", rendered["mcpServers"])
    self.assertEqual({"command": "keep-me", "args": ["--exact"]}, rendered["mcpServers"]["user-owned"])
    self.assertEqual({"url": "https://mcp.context7.com/mcp"}, rendered["mcpServers"]["context7"])
    legacy["mcpServers"]["shaft-memory"]["args"][2] = "@aictx/memory@0.2.1"
    rendered = json.loads(module.json_content(json.dumps(legacy).encode()))
    self.assertNotIn("shaft-memory", rendered["mcpServers"])
  def test_legacy_mcp_aliases_preserve_foreign_lookalikes_exactly(self):
    module = _hosts()
    canonical = {"command": "mempalace-mcp", "args": [], "cwd": ".", }
    variants = (
        {**canonical, "env": {"CUSTOM": "1"}},
        {**canonical, "cwd": "/opt/custom"},
        {**canonical, "required": False},
        {**canonical, "approval": "always"},
        {"command": "mempalace-mcp", "args": []},
        {"command": "/opt/custom/mempalace-mcp", "args": [], "cwd": "."},
    )
    for server in variants:
      with self.subTest(server=server):
        rendered = json.loads(module.json_content(json.dumps({"mcpServers": {"mempalace": server}}).encode()))
        self.assertEqual(server, rendered["mcpServers"]["mempalace"])
  def test_exact_legacy_wrapped_mempalace_alias_migrates(self):
    module = _hosts()
    legacy = {"mcpServers": {"mempalace": {"command": "python3", "args": [".chaos-engine/tool.py", "mempalace-mcp", "--palace", ".chaos-engine-state/mempalace", "--backend", "sqlite_exact", ], "cwd": ".", }}}
    rendered = json.loads(module.json_content(json.dumps(legacy).encode()))
    self.assertNotIn("mempalace", rendered["mcpServers"])
    self.assertEqual([".chaos-engine/tool.py", "mempalace-mcp"], rendered["mcpServers"]["chaosengine-mempalace"]["args"])
  def test_frozen_base_store_aliases_migrate_but_mutations_survive(self):
    module = _hosts()
    server = {
        "command": "python3",
        "args": [".chaos-engine/tool.py", "mempalace-mcp", "--palace", ".chaos-engine-state/mempalace", "--backend", "sqlite_exact"],
        "commandWindows": "py",
        "argsWindows": ["-3", ".chaos-engine/tool.py", "mempalace-mcp", "--palace", ".chaos-engine-state/mempalace", "--backend", "sqlite_exact"],
        "cwd": ".",
        "env": {"MEMPALACE_BACKEND": "sqlite_exact", "MEMPALACE_EMBEDDING_MODEL": "minilm"},
    }
    rendered = json.loads(module.json_content(json.dumps({"mcpServers": {"mempalace": server}}).encode()))
    self.assertNotIn("mempalace", rendered["mcpServers"])
    mutated = {**server, "required": False}
    rendered = json.loads(module.json_content(json.dumps({"mcpServers": {"mempalace": mutated}}).encode()))
    self.assertEqual(mutated, rendered["mcpServers"]["mempalace"])
    block = (
        '[mcp_servers.shaft-memory]\ncommand = "npx"\n'
        'args = ["--yes", "--package", "@aictx/memory@0.2.1", "--", "memory-mcp"]\n'
        'cwd = ".."\nenabled_tools = ["load_memory", "search_memory", "inspect_memory", "remember_memory"]\n'
        'default_tools_approval_mode = "auto"\nstartup_timeout_sec = 30\ntool_timeout_sec = 60\n'
        'required = false\n\n[mcp_servers.shaft-memory.tools.remember_memory]\napproval_mode = "prompt"\n'
    )
    self.assertNotIn("shaft-memory", module.codex_content(block.encode()).decode())
    self.assertIn("shaft-memory", module.codex_content(block.replace('cwd = ".."', 'cwd = "/custom"').encode()).decode())
  def test_mcp_frame_parser_rejects_schema_invalid_messages(self):
    module = _hosts()
    invalid = ('{"jsonrpc":"2.0","id":true,"method":"x"}', '{"jsonrpc":"2.0","method":"x","params":1}', '{"jsonrpc":"2.0","id":1,"error":"bad"}')
    for frame in invalid:
      with self.subTest(frame=frame), self.assertRaisesRegex(ValueError, "invalid MCP"):
        module.parse_mcp_stdout_frames(frame + "\n")
  def test_account_mcp_servers_share_the_project_wrappers(self):
    module = _hosts()
    commands = {"memory-mcp": "/home/user tools/bin/memory-mcp", "mempalace-mcp": "/home/user tools/bin/mempalace-mcp", }
    servers = module.owned_servers(account_commands=commands, with_mcp=True)
    command, prefix = module.interpreter()
    self.assertEqual(command, servers["chaosengine-memory"]["command"])
    self.assertEqual([*prefix, ".chaos-engine/tool.py", "memory-mcp"], servers["chaosengine-memory"]["args"])
    self.assertEqual(command, servers["chaosengine-mempalace"]["command"])
    self.assertEqual([*prefix, ".chaos-engine/tool.py", "mempalace-mcp"], servers["chaosengine-mempalace"]["args"])
    windows = module.owned_servers("nt", account_commands=commands, with_mcp=True)
    self.assertNotEqual("python3", windows["chaosengine-memory"]["command"])
    self.assertEqual(".", servers["chaosengine-mempalace"]["cwd"])
    legacy = {
        "command": "python3",
        "args": [".chaos-engine/tool.py", "mempalace-mcp", "--palace", ".chaos-engine-state/mempalace", "--backend", "sqlite_exact", ],
        "commandWindows": "py",
        "argsWindows": ["-3", ".chaos-engine/tool.py", "mempalace-mcp", "--palace", ".chaos-engine-state/mempalace", "--backend", "sqlite_exact", ],
        "cwd": ".",
        "env": dict(module.MEMPALACE_MCP_ENV),
    }
    self.assertTrue(module.replaceable_owned_server("chaosengine-mempalace", legacy, servers["chaosengine-mempalace"]))
  def test_native_maven_tools_runtime_uses_resolved_host_paths(self):
    module = _hosts()
    java = Path(r"C:\runtime\jdk-25\bin\java.exe")
    jar = Path(r"C:\runtime\maven-tools-mcp\3.2.0\server.jar")
    servers = module.owned_servers("nt", maven_runtime=(java, jar))
    maven = servers["maven-tools-mcp"]
    self.assertIn("tool.py", " ".join(str(item) for item in maven["args"]))
    self.assertIn("maven-tools-mcp", maven["args"])
    self.assertNotIn(str(jar), str(maven))
    self.assertNotEqual("docker", Path(str(maven["command"])).name.casefold())
  def test_explicit_maven_tools_docker_mode_pins_resolved_image(self):
    module = _hosts()
    servers = module.owned_servers(maven_docker=("/usr/bin/docker", "arvindand/maven-tools-mcp:3.2.1"))
    self.assertEqual({"command": "docker", "args": ["run", "-i", "--rm", "arvindand/maven-tools-mcp:3.2.1"], }, servers["maven-tools-mcp"])
  def test_native_maven_tools_runtime_is_rendered_for_both_host_configs(self):
    module = _hosts()
    java = Path(r"C:\runtime\jdk-25\bin\java.exe")
    jar = Path(r"C:\runtime\maven-tools-mcp\3.2.0\server.jar")
    before = _none_map(module)
    after = module.desired_content(before, maven_runtime=(java, jar))
    claude = json.loads(after[".mcp.json"])
    codex = after[".codex/config.toml"].decode("utf-8")
    maven = claude["mcpServers"]["maven-tools-mcp"]
    self.assertIn("maven-tools-mcp", maven["args"])
    self.assertIn("tool.py", " ".join(str(item) for item in maven["args"]))
    self.assertNotIn(str(jar), json.dumps(claude))
    self.assertIn("maven-tools-mcp", codex)
    self.assertIn("tool.py", codex)
    self.assertNotIn(str(jar).replace("\\", "\\\\"), codex)
    self.assertNotIn("spring.profiles.active", codex)
  def test_native_maven_tools_runtime_discovers_user_paths(self):
    module = _hosts()
    with _TDP() as root:
      java = root / "jdk-25/bin/java.exe"
      _mk(java.parent); java.write_bytes(b"java")
      jar = _jar_receipt(root / "data/ChaosEngine/tools/maven-tools-mcp/3.2.0/maven-tools-mcp-3.2.0.jar")
      with mock.patch.dict(module.discover_maven_tools_runtime.__globals__, {"java_major": lambda c: 25 if c == java.resolve() else None}), mock.patch.dict(os.environ, {"CHAOSENGINE_JAVA": str(java), "CHAOSENGINE_MAVEN_TOOLS_MCP_JAR": ""}, clear=False), mock.patch.object(module, "maven_tools_data_root", return_value=root / "data"):
        self.assertEqual((java.resolve(), jar.resolve()), module.discover_maven_tools_runtime())
  def test_posix_runtime_ignores_localappdata_when_xdg_is_set(self):
    module = _hosts()
    with _TDP() as root:
      java = root / "jdk-25/bin/java"
      _mk(java.parent); java.write_bytes(b"java")
      jar = _jar_receipt(root / "xdg-data/ChaosEngine/tools/maven-tools-mcp/3.2.0/maven-tools-mcp-3.2.0.jar")
      with mock.patch.dict(
          os.environ,
          {"LOCALAPPDATA": str(root / "windows-data"), "XDG_DATA_HOME": str(root / "xdg-data"), "CHAOSENGINE_JAVA": str(java), "CHAOSENGINE_MAVEN_TOOLS_MCP_JAR": "", "JAVA_HOME": "", },
          clear=False,
      ), mock.patch.object(module.os, "name", "posix"), mock.patch.object(module, "Path", type(root)), mock.patch.object(module, "java_major", return_value=25):
        self.assertEqual((java.resolve(), jar.resolve()), module.discover_maven_tools_runtime())
  def test_native_maven_tools_runtime_rejects_unreceipted_or_changed_jar(self):
    module = _hosts()
    with _TD() as temporary:
      jar = Path(temporary) / "maven-tools-mcp-3.2.0.jar"
      jar.write_bytes(b"not-a-jar")
      self.assertIsNone(module.verified_maven_tools_jar(jar))
      _jar_receipt(jar, data=b"not-a-jar")
      self.assertEqual(jar.resolve(), module.verified_maven_tools_jar(jar))
      jar.write_bytes(b"changed")
      self.assertIsNone(module.verified_maven_tools_jar(jar))
  def test_maven_tools_cache_status_and_purge_are_receipt_bounded(self):
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      version = root / module.MAVEN_TOOLS_MCP_VERSION
      jar = version / f"maven-tools-mcp-{module.MAVEN_TOOLS_MCP_VERSION}.jar"
      self._assert_mt(module, root, "absent")
      _maven_cache(module, root)
      self._assert_mt(module, root, "healthy")
      _wt(version / "unknown.txt", "unknown")
      self._assert_mt(module, root)
      with self.assertRaisesRegex(ValueError, "unknown"):
        module.purge_maven_tools_cache(module.MAVEN_TOOLS_MCP_VERSION, root=root)
      (version / "unknown.txt").unlink()
      self.assertEqual("purged", module.purge_maven_tools_cache(module.MAVEN_TOOLS_MCP_VERSION, root=root)["status"])
      self.assertEqual("absent", module.purge_maven_tools_cache(module.MAVEN_TOOLS_MCP_VERSION, root=root)["status"])
  def test_discard_invalid_maven_tools_cache_removes_bad_receipt_tree(self):
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      _, version, jar = _maven_cache(module, root, sha="0" * 64)
      self._assert_mt(module, root)
      self.assertEqual("discarded", module.discard_invalid_maven_tools_cache(module.MAVEN_TOOLS_MCP_VERSION, root=root)["status"])
      self._assert_mt(module, root, "absent")
      self.assertFalse(version.exists())
      _maven_cache(module, root)
      self._assert_mt(module, root, "healthy")
      with self.assertRaisesRegex(ValueError, "healthy cache requires purge"):
        module.discard_invalid_maven_tools_cache(module.MAVEN_TOOLS_MCP_VERSION, root=root)
  def test_discard_invalid_maven_tools_cache_unlinks_version_without_following(self):
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      outside = Path(temporary) / "outside"
      root.mkdir()
      outside.mkdir()
      marker = outside / "keep-me.txt"
      _wt(marker, "safe\n")
      version = root / module.MAVEN_TOOLS_MCP_VERSION
      self._symlink_or_skip(version, outside)
      self._assert_mt(module, root)
      self.assertEqual("discarded", module.discard_invalid_maven_tools_cache(module.MAVEN_TOOLS_MCP_VERSION, root=root)["status"])
      self.assertFalse(version.exists())
      self.assertTrue(marker.exists())
      self.assertTrue(outside.exists())
  def test_maven_tools_cache_reports_nonwaiting_lock_contention(self):
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      root.mkdir()
      with module.maven_tools_cache_lock(root):
        self._assert_mt(module, root, "busy")
        with self.assertRaisesRegex(RuntimeError, "already running"):
          module.purge_maven_tools_cache(module.MAVEN_TOOLS_MCP_VERSION, root=root)
        with self.assertRaisesRegex(RuntimeError, "already running"):
          module.discard_invalid_maven_tools_cache(module.MAVEN_TOOLS_MCP_VERSION, root=root)
  def test_maven_tools_cache_lock_waits_out_a_creator_still_writing_the_magic(self):
    """#6333: a reader racing the creator's write must not report a lock collision."""
    module = _hosts()
    for partial in (b"", module.MAVEN_TOOLS_CACHE_LOCK_MAGIC[:7]):
      with self.subTest(partial=partial), tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary) / "cache"
        root.mkdir()
        lock = root / module.MAVEN_TOOLS_CACHE_LOCK
        lock.write_bytes(partial)  # creator mid-write
        acquired = False
        finished = threading.Timer(0.2, lambda: lock.write_bytes(module.MAVEN_TOOLS_CACHE_LOCK_MAGIC))
        finished.start()
        try:
          with module.maven_tools_cache_lock(root):
            acquired = True
        finally:
          finished.cancel()
        self.assertTrue(acquired)
        self.assertEqual(module.MAVEN_TOOLS_CACHE_LOCK_MAGIC, lock.read_bytes())
  def test_maven_tools_cache_lock_still_rejects_foreign_contents_at_once(self):
    """#6333: only an empty or partial magic is waited out; foreign bytes fail fast."""
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      root.mkdir()
      (root / module.MAVEN_TOOLS_CACHE_LOCK).write_bytes(b"someone-else\n")
      started = time.monotonic()
      with self.assertRaisesRegex(ValueError, "lock collision"):
        with module.maven_tools_cache_lock(root):
          pass
      self.assertLess(time.monotonic() - started, 0.5)
  def test_maven_tools_cache_lock_reports_an_abandoned_partial_lock_after_the_grace(self):
    """#6333: a partial magic that never completes is still a collision, after a bounded wait."""
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      root.mkdir()
      (root / module.MAVEN_TOOLS_CACHE_LOCK).write_bytes(module.MAVEN_TOOLS_CACHE_LOCK_MAGIC[:3])
      started = time.monotonic()
      with mock.patch.object(module, "MAVEN_TOOLS_CACHE_LOCK_INIT_GRACE_SECONDS", 0.2):
        with self.assertRaisesRegex(ValueError, "lock collision"):
          with module.maven_tools_cache_lock(root):
            pass
      self.assertLess(time.monotonic() - started, 2.0)
  def test_maven_tools_cache_status_maps_inaccessible_lock_to_invalid(self):
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      root.mkdir()
      with mock.patch.object(module.os, "open", side_effect=PermissionError("denied")):
        observed = module.maven_tools_cache_status(root=root)
      self.assertEqual("invalid", observed["status"])
      self.assertNotIn("denied", json.dumps(observed))
  def test_maven_tools_cache_status_maps_accessibility_race_to_invalid(self):
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      with mock.patch.object(module, "_validate_cache_path"), mock.patch.object(module, "is_link_or_reparse", side_effect=PermissionError("denied")):
        observed = module.maven_tools_cache_status(root=root)
      self.assertEqual("invalid", observed["status"])
      self.assertNotIn("denied", json.dumps(observed))
  def test_maven_tools_cache_rejects_linked_version_directory(self):
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      outside = Path(temporary) / "outside"
      root.mkdir()
      outside.mkdir()
      version = root / module.MAVEN_TOOLS_MCP_VERSION
      self._symlink_or_skip(version, outside)
      self._assert_mt(module, root)
      with self.assertRaisesRegex(ValueError, "linked|invalid"):
        module.purge_maven_tools_cache(module.MAVEN_TOOLS_MCP_VERSION, root=root)
      self.assertTrue(outside.exists())
  def test_maven_tools_cache_status_reports_linked_root_as_invalid(self):
    module = _hosts()
    with _TD() as temporary:
      outside = Path(temporary) / "outside"
      root = Path(temporary) / "cache-link"
      outside.mkdir()
      self._symlink_or_skip(root, outside)
      self._assert_mt(module, root)
  def test_maven_tools_cache_status_reports_foreign_lock_as_invalid(self):
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      root.mkdir()
      _wt(root / module.MAVEN_TOOLS_CACHE_LOCK, "foreign")
      self._assert_mt(module, root)
  def test_maven_tools_cache_rejects_linked_ancestor_and_hard_linked_pair(self):
    module = _hosts()
    with _TD() as temporary:
      base = Path(temporary)
      data = base / "data"
      outside_component = base / "outside/ChaosEngine"
      _, version, jar = _maven_cache(module, outside_component / "tools/maven-tools-mcp")
      data.mkdir()
      self._symlink_or_skip(data / "ChaosEngine", outside_component)
      apparent_root = data / "ChaosEngine/tools/maven-tools-mcp"
      self._assert_mt(module, apparent_root)
      with self.assertRaises(ValueError):
        module.purge_maven_tools_cache(module.MAVEN_TOOLS_MCP_VERSION, root=apparent_root)
      self.assertTrue(jar.exists())
      (data / "ChaosEngine").unlink()
      real_root = data / "ChaosEngine/tools/maven-tools-mcp"
      shutil.copytree(outside_component / "tools/maven-tools-mcp", real_root)
      hard_link = base / "jar-hard-link"
      try:
        os.link(real_root / module.MAVEN_TOOLS_MCP_VERSION / jar.name, hard_link)
      except OSError as error:
        self.skipTest(f"hard links unavailable: {error}")
      self._assert_mt(module, real_root)
      with self.assertRaises(ValueError):
        module.purge_maven_tools_cache(module.MAVEN_TOOLS_MCP_VERSION, root=real_root)
      self.assertTrue(hard_link.exists())
  def test_default_maven_cache_rejects_link_above_configured_data_root(self):
    module = _hosts()
    with _TD() as temporary:
      base = Path(temporary)
      outside = base / "outside"
      alias = base / "alias"
      _, version, jar = _maven_cache(module, outside / "data/ChaosEngine/tools/maven-tools-mcp")
      self._symlink_or_skip(alias, outside)
      variable = "LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME"
      with mock.patch.dict(os.environ, {variable: str(alias / "data")}, clear=False):
        self.assertEqual("invalid", module.maven_tools_cache_status()["status"])
        with self.assertRaises(ValueError):
          module.purge_maven_tools_cache(module.MAVEN_TOOLS_MCP_VERSION)
      self.assertTrue(jar.exists())
  def test_manual_maven_cache_publication_is_atomic_and_reuses_healthy(self):
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      staging = Path(temporary) / "staging-unique"
      jar = _jar_receipt(staging / f"maven-tools-mcp-{module.MAVEN_TOOLS_MCP_VERSION}.jar", module.MAVEN_TOOLS_MCP_VERSION, module.MAVEN_TOOLS_MCP_COMMIT, name=module.MAVEN_TOOLS_MCP_RECEIPT)
      target = module.publish_maven_tools_cache(staging, root=root)
      self.assertEqual(root / module.MAVEN_TOOLS_MCP_VERSION, target)
      self.assertFalse(staging.exists())
      replacement = Path(temporary) / "staging-replacement"
      shutil.copytree(target, replacement)
      reused = module.publish_maven_tools_cache(replacement, root=root)
      self.assertEqual(target, reused)
      self._assert_mt(module, root, "healthy")
      self.assertTrue(replacement.exists())
  def test_manual_maven_cache_publication_refuses_last_moment_invalid_target(self):
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      staging = Path(temporary) / "staging-unique"
      jar = _jar_receipt(staging / f"maven-tools-mcp-{module.MAVEN_TOOLS_MCP_VERSION}.jar", module.MAVEN_TOOLS_MCP_VERSION, module.MAVEN_TOOLS_MCP_COMMIT, name=module.MAVEN_TOOLS_MCP_RECEIPT)
      def collide(_source, target):
        target.mkdir()
        raise FileExistsError(target)
      with mock.patch.object(module, "_rename_no_replace", side_effect=collide):
        with self.assertRaisesRegex(ValueError, "already exists"):
          module.publish_maven_tools_cache(staging, root=root)
      self.assertTrue(staging.exists())
      self.assertTrue((root / module.MAVEN_TOOLS_MCP_VERSION).exists())
  def test_manual_maven_cache_publication_reuses_last_moment_healthy_target(self):
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      staging = Path(temporary) / "staging-unique"
      jar = _jar_receipt(staging / f"maven-tools-mcp-{module.MAVEN_TOOLS_MCP_VERSION}.jar", module.MAVEN_TOOLS_MCP_VERSION, module.MAVEN_TOOLS_MCP_COMMIT, name=module.MAVEN_TOOLS_MCP_RECEIPT)
      def collide(source, target):
        shutil.copytree(source, target)
        raise FileExistsError(target)
      with mock.patch.object(module, "_rename_no_replace", side_effect=collide):
        reused = module.publish_maven_tools_cache(staging, root=root)
      self.assertEqual(root / module.MAVEN_TOOLS_MCP_VERSION, reused)
      self._assert_mt(module, root, "healthy")
      self.assertTrue(staging.exists())
  def test_native_no_replace_rename_preserves_both_directories(self):
    module = _hosts()
    with _TD() as temporary:
      source = Path(temporary) / "source"
      target = Path(temporary) / "target"
      source.mkdir()
      target.mkdir()
      with self.assertRaises(OSError):
        module._rename_no_replace(source, target)
      self.assertTrue(source.is_dir())
      self.assertTrue(target.is_dir())
  def test_maven_cache_purge_does_not_remove_replacement_directory(self):
    module = _hosts()
    with _TD() as temporary:
      root = Path(temporary) / "cache"
      _, version, jar = _maven_cache(module, root)
      owned_empty = Path(temporary) / "owned-empty"
      original = module._rmdir_stable_cache_directory
      def replace_before_remove(path, expected):
        path.rename(owned_empty)
        path.mkdir()
        return original(path, expected)
      with mock.patch.object(module, "_rmdir_stable_cache_directory", side_effect=replace_before_remove):
        with self.assertRaisesRegex(ValueError, "changed before purge"):
          module.purge_maven_tools_cache(module.MAVEN_TOOLS_MCP_VERSION, root=root)
      self.assertTrue(owned_empty.is_dir())
      self.assertTrue(any(path.is_dir() for path in root.iterdir() if path.name.startswith(".purged-")))
      self._assert_mt(module, root)
  def test_two_projects_reuse_one_immutable_maven_cache_pair(self):
    module = _hosts()
    with _TDP() as root:
      data = root / "data"
      cache = data / "ChaosEngine/tools/maven-tools-mcp"
      _, version, jar = _maven_cache(module, cache)
      java = root / "java.exe"
      java.write_bytes(b"java")
      projects = [root / "one", root / "two"]
      for project in projects:
        skill = project / ".chaos-engine/skills/chaos-engine/SKILL.md"
        skill.parent.mkdir(parents=True)
        _wt(skill, "skill")
      data_variable = "LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME"
      before = hashlib.sha256(jar.read_bytes()).hexdigest()
      with mock.patch.dict(os.environ, {data_variable: str(data), "CHAOSENGINE_JAVA": str(java), "CHAOSENGINE_MAVEN_TOOLS_MCP_JAR": ""}, clear=False), mock.patch.object(module, "java_major", return_value=25), mock.patch.object(
          module, "project_identity_name", side_effect=("one", "two")
      ):
        for project in projects:
          _inst1(module, project)
      for project in projects:
        configured = _rj(project / ".mcp.json")
        maven = configured["mcpServers"]["maven-tools-mcp"]
        self.assertIn("maven-tools-mcp", maven["args"])
        self.assertIn("tool.py", " ".join(str(item) for item in maven["args"]))
        self.assertNotIn(str(jar.resolve()), json.dumps(configured))
      self.assertEqual(before, hashlib.sha256(jar.read_bytes()).hexdigest())
  def test_native_maven_tools_runtime_resolves_path_java_symlink(self):
    module = _hosts()
    with _TDP() as root:
      real_java = root / "jdk-25/bin/java"
      linked_java = root / "bin/java"
      jar = root / "maven-tools-mcp-3.2.0.jar"
      real_java.parent.mkdir(parents=True)
      linked_java.parent.mkdir(parents=True)
      real_java.write_bytes(b"java")
      self._symlink_or_skip(linked_java, real_java, is_dir=False)
      _jar_receipt(jar)
      with mock.patch.dict(module.discover_maven_tools_runtime.__globals__, {"java_major": lambda c: 25 if c == real_java.resolve() else None}), mock.patch.dict(os.environ, {"LOCALAPPDATA": str(root / "data"), "CHAOSENGINE_MAVEN_TOOLS_MCP_JAR": str(jar)}, clear=True), mock.patch.object(module.shutil, "which", return_value=str(linked_java)):
        self.assertEqual((real_java.resolve(), jar.resolve()), module.discover_maven_tools_runtime())
  def test_native_maven_tools_runtime_accepts_a_reparse_java_file(self):
    module = _hosts()
    with _TDP() as root:
      java = root / "jdk-25/bin/java.exe"
      jar = root / "maven-tools-mcp-3.2.3.jar"
      java.parent.mkdir(parents=True)
      java.write_bytes(b"java")
      _jar_receipt(jar, "3.2.3")
      resolved_java = java.resolve()
      with mock.patch.dict(module.discover_maven_tools_runtime.__globals__, {"java_major": lambda c: 25 if c == resolved_java else None, "is_link_or_reparse": lambda p: Path(p) == resolved_java}), mock.patch.dict(os.environ, {"CHAOSENGINE_JAVA": str(java), "CHAOSENGINE_MAVEN_TOOLS_MCP_JAR": str(jar)}, clear=True):
        self.assertEqual((resolved_java, jar.resolve()), module.discover_maven_tools_runtime())
  def test_native_maven_tools_runtime_skips_an_older_java_home(self):
    module = _hosts()
    with _TDP() as root:
      binary = "java.exe" if os.name == "nt" else "java"
      java17 = root / "jdk-17/bin" / binary
      java25 = root / "jdk-25/bin" / binary
      jar = root / "maven-tools-mcp-3.2.3.jar"
      java17.parent.mkdir(parents=True)
      java25.parent.mkdir(parents=True)
      java17.write_bytes(b"java17")
      java25.write_bytes(b"java25")
      _jar_receipt(jar, "3.2.3")
      resolved17, resolved25 = java17.resolve(), java25.resolve()
      with mock.patch.dict(module.discover_maven_tools_runtime.__globals__, {"java_major": lambda c: 17 if c == resolved17 else 25 if c == resolved25 else None}), mock.patch.dict(os.environ, {"JAVA_HOME": str(java17.parent.parent), "CHAOSENGINE_MAVEN_TOOLS_MCP_JAR": str(jar)}, clear=True), mock.patch.object(module.shutil, "which", return_value=str(java25)):
        self.assertEqual((resolved25, jar.resolve()), module.discover_maven_tools_runtime())
  def test_legacy_docker_maven_server_is_removed_during_host_rendering(self):
    module = _hosts()
    legacy_json = json.dumps({"mcpServers": {"maven-tools-mcp": module.LEGACY_MAVEN_TOOLS_SERVER}}).encode()
    legacy_toml = ('[mcp_servers.maven-tools-mcp]\ncommand = "docker"\n' 'args = ["run", "-i", "--rm", "arvindand/maven-tools-mcp:3.2.0"]\n' "required = false\n").encode()
    rendered_json = json.loads(module.json_content(legacy_json))
    rendered_toml = module.codex_content(legacy_toml).decode()
    self.assertNotIn("maven-tools-mcp", rendered_json["mcpServers"])
    self.assertNotIn("docker", rendered_toml.casefold())
    rendered_crlf = module.codex_content(legacy_toml.replace(b"\n", b"\r\n")).decode()
    self.assertNotIn("docker", rendered_crlf.casefold())
    managed = module.codex_content(None)
    for legacy in (legacy_toml, legacy_toml.replace(b"\n", b"\r\n")):
      rerendered = module.codex_content(managed + b"\n" + legacy).decode()
      self.assertIn("# CHAOSENGINE:START", rerendered)
      self.assertNotIn("docker", rerendered.casefold())
  def test_exact_legacy_native_maven_codex_block_is_replaced(self):
    module = _hosts()
    java = Path("/usr/lib/jvm/java-25/bin/java")
    old_jar = Path("/home/user/.local/share/ChaosEngine/tools/maven-tools-mcp/3.2.0/" "maven-tools-mcp-3.2.0.jar")
    new_jar = Path("/cache/maven-tools-mcp-3.2.1.jar")
    old = module.legacy_portable_codex_block().replace(
        "# CHAOSENGINE:END\n",
        '\n[mcp_servers."maven-tools-mcp"]\n'
        f"command = {json.dumps(str(java))}\n"
        f'args = ["-jar", {json.dumps(str(old_jar))}, '
        '"--spring.profiles.active=docker,no-context7"]\n'
        "# CHAOSENGINE:END\n",
    ).encode()
    rendered = module.codex_content(old, maven_runtime=(java, new_jar)).decode()
    self.assertIn("tool.py", rendered)
    self.assertIn("maven-tools-mcp", rendered)
    self.assertNotIn(str(new_jar), rendered)
    self.assertNotIn(str(old_jar), rendered)
    mutated = old.replace(b"docker,no-context7", b"docker,no-context7,custom")
    healed = module.codex_content(mutated, maven_runtime=(java, new_jar)).decode()
    self.assertIn("tool.py", healed)
    self.assertNotIn(str(new_jar), healed)
    self.assertNotIn("docker,no-context7,custom", healed)
    self.assertIn("# CHAOSENGINE:START", healed)
  def test_legacy_context7_server_removal_does_not_leave_orphaned_fields(self):
    module = _hosts()
    legacy = ('[mcp_servers.context7]\ncommand = "npx"\n' 'args = ["-y", "@upstash/context7-mcp"]\nrequired = false\n').encode()
    rendered = module.codex_content(legacy).decode()
    self.assertNotIn("@upstash/context7-mcp", rendered)
    self.assertNotIn("required = false", rendered)
    self.assertIn('url = "https://mcp.context7.com/mcp"', rendered)
    rerendered = module.codex_content(("\n\nrequired = false\n" + rendered).encode()).decode()
    self.assertNotIn("required = false", rerendered)
  def test_existing_unrelated_config_is_preserved_and_owned_collision_fails_closed(self):
    module = _hosts()
    with _TmpConsumer() as project:
      _wj(project.joinpath(".mcp.json"), {"mcpServers": {"other": {"command": "other"}}})
      module.install(project)
      merged = json.loads(project.joinpath(".mcp.json").read_text(encoding="utf-8"))
      self.assertEqual("other", merged["mcpServers"]["other"]["command"])
      before = project.joinpath(".mcp.json").read_bytes()
      merged["mcpServers"]["chaosengine-memory"] = {"command": "user-owned"}
      _wj(project.joinpath(".mcp.json"), merged)
      collision = project.joinpath(".mcp.json").read_bytes()
      with self.assertRaisesRegex(ValueError, "drift"):
        module.install(project)
      self.assertEqual(collision, project.joinpath(".mcp.json").read_bytes())
      self.assertNotEqual(before, collision)
  def test_late_orphan_owned_codex_section_self_heals_and_keeps_foreign(self):
    module = _hosts()
    with _TmpConsumer() as project:
      project.joinpath(".codex").mkdir()
      _wt(project.joinpath(".codex/config.toml"), '[mcp_servers."chaosengine-memory"]\ncommand = "mine"\n' '[mcp_servers.foreign-keep]\ncommand = "keep-me"\n')
      module.install(project)
      codex = _rt(project.joinpath(".codex/config.toml"))
      self.assertIn("# CHAOSENGINE:START", codex)
      self.assertIn("foreign-keep", codex)
      self.assertIn("keep-me", codex)
      self.assertNotIn('command = "mine"', codex)
  def test_failed_install_never_deletes_a_concurrent_adapter_replacement(self):
    module = _hosts()
    with _TmpConsumer() as project:
      first = project / ".agents/skills/chaos-engine/SKILL.md"
      second = project / ".claude/skills/chaos-engine/SKILL.md"
      original = module.atomic_write
      def interleave(root, path, content, expected):
        if path == second:
          raise RuntimeError("later write failed")
        original(root, path, content, expected)
        if path == first:
          _wt(path, "concurrent user content\n")
      with mock.patch.object(module, "atomic_write", side_effect=interleave):
        with self.assertRaises(Exception):
          module.install(project)
      self.assertEqual("concurrent user content\n", _rt(first))
  def test_atomic_write_does_not_overwrite_a_last_moment_replacement(self):
    module = _hosts()
    with _TD() as temporary:
      project = Path(temporary) / "consumer"
      project.mkdir()
      module.host_anchor(project, create=True)
      target = project / "AGENTS.md"
      target.write_bytes(b"before\n")
      original = os.link
      def interleave(source, destination, *args, **kwargs):
        if Path(destination) == target:
          target.write_bytes(b"concurrent\n")
        return original(source, destination, *args, **kwargs)
      with mock.patch.object(os, "link", interleave):
        with self.assertRaises(Exception):
          module.atomic_write(project, target, b"owned\n", b"before\n")
      self.assertEqual(b"concurrent\n", target.read_bytes())
  def test_prepare_uninstall_does_not_delete_a_last_moment_replacement(self):
    module = _hosts()
    with _TmpConsumer() as project:
      module.install(project)
      target = project / ".agents/skills/chaos-engine/SKILL.md"
      original = Path.replace
      def interleave(path, destination, *args, **kwargs):
        if path == target:
          target.write_bytes(b"concurrent\n")
        return original(path, destination, *args, **kwargs)
      with mock.patch.object(Path, "replace", interleave):
        with self.assertRaises(Exception):
          module.prepare_uninstall(project)
      self.assertEqual(b"concurrent\n", target.read_bytes())
  def test_unsupported_hard_links_fail_before_user_files_move(self):
    module = _hosts()
    with _TmpConsumer() as project:
      target = project / "AGENTS.md"
      target.write_bytes(b"user\n")
      with mock.patch.object(os, "link", side_effect=OSError(errno.ENOTSUP, "unsupported")):
        with self.assertRaisesRegex(ValueError, "hard links"):
          module.install(project)
      self.assertEqual(b"user\n", target.read_bytes())
  def test_write_and_remove_scratch_states_are_recovered_on_retry(self):
    module = _hosts()
    with _TD() as temporary:
      project = Path(temporary) / "consumer"
      project.mkdir()
      module.host_anchor(project, create=True)
      target = project / "AGENTS.md"
      target.write_bytes(b"before\n")
      old = target.with_name(f".{target.name}.chaos-engine-old")
      write_payload = (b"AGENTS.md\0" + module.sha256_bytes(b"before\n").encode() + b"\0" + module.sha256_bytes(b"after\n").encode())
      write_claim = module.ensure_claim(project, target.with_name(f".{target.name}.chaos-engine-write-claim"), "host-write", write_payload)
      self.assertEqual(b"", write_claim.read_bytes())
      self.assertFalse(target.with_name(f".{target.name}.chaos-engine-write-claim").exists())
      target.replace(old)
      module.atomic_write(project, target, b"after\n", b"before\n")
      self.assertEqual(b"after\n", target.read_bytes())
      self.assertFalse(old.exists())
      removed = target.with_name(f".{target.name}.chaos-engine-removed")
      remove_payload = (b"AGENTS.md\0" + module.sha256_bytes(b"after\n").encode())
      remove_claim = module.ensure_claim(project, target.with_name(f".{target.name}.chaos-engine-remove-claim"), "host-remove", remove_payload)
      self.assertEqual(b"", remove_claim.read_bytes())
      self.assertFalse(target.with_name(f".{target.name}.chaos-engine-remove-claim").exists())
      target.replace(removed)
      module.atomic_remove(project, target, b"after\n")
      self.assertFalse(target.exists())
      self.assertFalse(removed.exists())
  def test_completed_write_recovery_clears_claim_for_the_next_generation(self):
    module = _hosts()
    with _TD() as temporary:
      project = Path(temporary) / "consumer"
      project.mkdir()
      module.host_anchor(project, create=True)
      target = project / "AGENTS.md"
      target.write_bytes(b"new\n")
      old = target.with_name(f".{target.name}.chaos-engine-old")
      old.write_bytes(b"old\n")
      payload = (b"AGENTS.md\0" + module.sha256_bytes(b"old\n").encode() + b"\0" + module.sha256_bytes(b"new\n").encode())
      claim = module.ensure_claim(project, target.with_name(f".{target.name}.chaos-engine-write-claim"), "host-write", payload)
      module.atomic_write(project, target, b"new\n", b"old\n")
      self.assertFalse(old.exists())
      self.assertFalse(claim.exists())
      module.atomic_write(project, target, b"later\n", b"new\n")
      self.assertEqual(b"later\n", target.read_bytes())
  def test_foreign_prefix_publication_scratch_is_never_claimed_or_deleted(self):
    module = _hosts()
    with _TD() as temporary:
      project = Path(temporary) / "consumer"
      project.mkdir()
      module.host_anchor(project, create=True)
      target = project / "AGENTS.md"
      target.write_bytes(b"before\n")
      scratch = target.with_name(f".{target.name}.chaos-engine-new")
      scratch.write_bytes(b"a")
      with self.assertRaisesRegex(ValueError, "publication scratch collision"):
        module.atomic_write(project, target, b"after\n", b"before\n")
      self.assertEqual(b"before\n", target.read_bytes())
      self.assertEqual(b"a", scratch.read_bytes())
      self.assertFalse(target.with_name(f".{target.name}.chaos-engine-write-claim").exists())
  def _ms(self,b,h):
   e=_hosts()
   c=Path(b)/'consumer'
   c.mkdir()
   e.host_anchor(c,create=True)
   f=c/'.agents/skills/chaos-engine/SKILL.md'
   assert not f.parent.exists()
   return(e,c,f)
  def test_atomic_write_creates_missing_parent_before_claim(self):
   with tempfile.TemporaryDirectory()as b:
    e,c,f=self._ms(b,'chaos_engine_hosts_missing_parent')
    e.atomic_write(c,f,b'skill\n',None)
    assert b'skill\n'==f.read_bytes()
    a=[g.name for g in f.parent.iterdir()if'chaos-engine-write-claim'in g.name or g.name.endswith(('.chaos-engine-new','.chaos-engine-old'))]
    assert[]==a
  def test_atomic_remove_missing_parent_raises_value_error(self):
   with tempfile.TemporaryDirectory()as b:
    e,c,f=self._ms(b,'chaos_engine_hosts_remove_missing_parent')
    with self.assertRaises(ValueError)as d:
     e.atomic_remove(c,f,b'skill\n')
    assert'changed before removal'in str(d.exception);assert not isinstance(d.exception,FileNotFoundError)
  def test_partial_fixed_transaction_claim_never_bricks_install_retry(self):
    module = _hosts()
    with _TmpConsumer() as project:
      _wj(project.joinpath(".chaos-engine/manifest.json"), {"hostToken": "b" * 64})
      partial = project / f".{module.RECEIPT_NAME}.chaos-engine-write-claim"
      partial.write_bytes(b"partial")
      with self.assertRaisesRegex(ValueError, "claim collision"):
        module.install(project)
      self.assertEqual(b"partial", partial.read_bytes())
      partial.unlink()
      module.install(project)
      self.assertEqual("healthy", module.verify(project)["status"])
  def test_preexisting_legacy_anchor_is_preserved_and_rejected(self):
    module = _hosts()
    with _TmpConsumer() as project:
      anchor = project / module.ANCHOR_NAME
      anchor.write_bytes(b"u" * 32)
      with self.assertRaisesRegex(ValueError, "anchor collision"):
        module.install(project)
      self.assertEqual(b"u" * 32, anchor.read_bytes())
      self.assertFalse(project.joinpath(module.RECEIPT_NAME).exists())
  def test_preexisting_patterned_anchor_is_preserved_and_rejected(self):
    module = _hosts()
    with _TmpConsumer() as project:
      anchor = project / f"{module.ACTIVE_ANCHOR_PREFIX}{'a' * 64}"
      anchor.write_bytes(b"")
      with self.assertRaisesRegex(ValueError, "anchor collision"):
        module.install(project)
      self.assertTrue(anchor.exists())
      self.assertFalse(project.joinpath(module.RECEIPT_NAME).exists())
  def test_anchor_creation_is_complete_and_recoverable_from_its_name(self):
    module = _hosts()
    with _TmpConsumer() as project:
      _wj(project.joinpath(".chaos-engine/manifest.json"), {"hostToken": "b" * 64})
      anchor = module.host_anchor_path(project, create=True)
      self.assertEqual(b"", anchor.read_bytes())
      self.assertEqual(32, len(module.host_anchor(project)))
      module.install(project)
      self.assertEqual("healthy", module.verify(project)["status"])
  def test_uninstall_retries_after_receipt_was_deleted_before_anchor_cleanup(self):
    module = _hosts()
    with _TmpConsumer() as project:
      module.install(project)
      module.prepare_uninstall(project)
      original = Path.unlink
      def interrupt(path, *args, **kwargs):
        if path.name.startswith((module.REMOVING_ANCHOR_PREFIX, module.STATE_REMOVING_ANCHOR_PREFIX)):
          raise OSError("anchor cleanup failed")
        return original(path, *args, **kwargs)
      with mock.patch.object(Path, "unlink", interrupt):
        with self.assertRaisesRegex(OSError, "anchor cleanup failed"):
          module.finalize_uninstall(project)
      self.assertFalse(project.joinpath(module.RECEIPT_NAME).exists())
      module.finalize_uninstall(project)
      self.assertFalse(module.host_anchor_paths(project))
  def test_receipt_cannot_claim_an_unrelated_empty_directory(self):
    module = _hosts()
    with _TmpConsumer() as project:
      module.install(project)
      victim = project / "valuable-empty"
      victim.mkdir()
      receipt_path = project / module.RECEIPT_NAME
      receipt = json.loads(_rt(receipt_path))
      receipt["createdDirectories"].append("valuable-empty")
      receipt.pop("integritySha256")
      receipt_path.write_bytes(module.receipt_bytes(receipt))
      with self.assertRaisesRegex(ValueError, "integrity drift"):
        module.prepare_uninstall(project)
      self.assertTrue(victim.is_dir())
  def test_installing_receipt_retry_finishes_every_directory_marker(self):
    module = _hosts()
    with _TmpConsumer() as project:
      original = module.prepare_created_directories
      def interrupt(root, receipt):
        first = receipt["createdDirectories"][0]
        partial = dict(receipt)
        partial["createdDirectories"] = [first]
        original(root, partial)
        raise SystemExit("crash")
      with mock.patch.object(module, "prepare_created_directories", side_effect=interrupt):
        with self.assertRaises(SystemExit):
          module.install(project)
      module.install(project)
      self.assertEqual("healthy", module.verify(project)["status"])
  def test_concurrent_empty_directory_is_never_claimed(self):
    module = _hosts()
    with _TmpConsumer() as project:
      original = Path.mkdir
      raced = project / ".agents"
      def interleave(path, *args, **kwargs):
        if path == raced and not path.exists():
          original(path)
        return original(path, *args, **kwargs)
      with mock.patch.object(Path, "mkdir", interleave):
        with self.assertRaisesRegex(ValueError, "directory claim collision"):
          module.install(project)
      self.assertTrue(raced.is_dir())
  def test_directory_removal_retries_after_marker_was_deleted(self):
    module = _hosts()
    with _TmpConsumer() as project:
      module.install(project)
      receipt = module.prepare_uninstall(project)
      owned = project / receipt["createdDirectories"][-1]
      marker = owned / module.DIRECTORY_MARKER
      module.write_directory_claim(project, receipt, receipt["createdDirectories"][-1])
      marker.unlink()
      module.finalize_uninstall(project)
      self.assertFalse(owned.exists())
  def test_linked_host_config_is_rejected_without_touching_external_content(self):
    module = _hosts()
    with _TDP() as root:
      project = root / "consumer"
      project.joinpath(".chaos-engine/skills/chaos-engine").mkdir(parents=True)
      project.joinpath(".chaos-engine/skills/chaos-engine/SKILL.md").write_text("# C\n")
      external = root / "external.json"
      _wt(external, '{"outside": true}\n')
      self._symlink_or_skip(project.joinpath(".mcp.json"), external, is_dir=False)
      with self.assertRaisesRegex(ValueError, "link or reparse"):
        module.install(project)
      self.assertEqual('{"outside": true}\n', _rt(external))
  def test_uninstall_restores_exact_before_images(self):
    module = _hosts()
    with _TmpConsumer() as project:
      project.joinpath("AGENTS.md").write_bytes(b"user instructions\r\n")
      _wt(project.joinpath(".mcp.json"), json.dumps({"mcpServers": {"other": {"command": "other"}}}) + "\n")
      before_agents = project.joinpath("AGENTS.md").read_bytes()
      before_mcp = project.joinpath(".mcp.json").read_bytes()
      before_directories = {path.relative_to(project).as_posix() for path in project.rglob("*") if path.is_dir()}
      module.install(project)
      module.uninstall(project)
      self.assertEqual(before_agents, project.joinpath("AGENTS.md").read_bytes())
      self.assertEqual(before_mcp, project.joinpath(".mcp.json").read_bytes())
      self.assertFalse(project.joinpath(module.RECEIPT_NAME).exists())
      self.assertFalse(project.joinpath(".agents/skills/chaos-engine/SKILL.md").exists())
      self.assertEqual(before_directories, {path.relative_to(project).as_posix() for path in project.rglob("*") if path.is_dir()})
  def test_upgrade_uninstall_removes_previous_receipt_blobs(self):
    module = _hosts()
    with _TmpConsumer() as project:
      project.joinpath("AGENTS.md").write_bytes(b"user instructions\r\n")
      _wt(project.joinpath(".mcp.json"), json.dumps({"mcpServers": {"other": {"command": "other"}}}) + "\n")
      before_directories = {path.relative_to(project).as_posix() for path in project.rglob("*") if path.is_dir()}
      _inst1(module, project)
      module.install(project, core_commit="2" * 40)
      module.uninstall(project)
      self.assertEqual(before_directories, {path.relative_to(project).as_posix() for path in project.rglob("*") if path.is_dir()})
  def test_live_memory_events_and_mempalace_config_survive_verify_and_uninstall(self):
    module = _hosts()
    with _TD() as temporary:
      project = _consumer(temporary, "# C\n", "utf-8")
      module.install(project)
      events = b'{"event":"live"}\n'
      project.joinpath(".memory/events.jsonl").write_bytes(events)
      yaml = project.joinpath("mempalace.yaml")
      live_yaml = yaml.read_bytes() + b"# live state\n"
      yaml.write_bytes(live_yaml)
      self.assertEqual("healthy", module.verify(project)["status"])
      module.uninstall(project)
      self.assertEqual(events, project.joinpath(".memory/events.jsonl").read_bytes())
      self.assertEqual(live_yaml, yaml.read_bytes())
  def test_late_failure_restores_actual_preflight_images_and_keeps_concurrent_events(self):
    module = _hosts()
    with _TD() as temporary:
      project = _consumer(temporary, "# C\n", "utf-8")
      _inst1(module, project)
      _wt(project.joinpath(".agents/skills/README.md"), "foreign README\n")
      before_receipt = project.joinpath(module.RECEIPT_NAME).read_bytes()
      snapshot = module.preflight(project)
      module.install(project, core_commit="2" * 40, upgrade_snapshot=snapshot)
      events = project / ".memory/events.jsonl"
      events.write_bytes(b'{"event":"concurrent"}\n')
      module.restore_snapshot(project, snapshot)
      self.assertEqual("foreign README\n", _rt(project.joinpath(".agents/skills/README.md")))
      self.assertEqual(b'{"event":"concurrent"}\n', events.read_bytes())
      self.assertEqual(before_receipt, project.joinpath(module.RECEIPT_NAME).read_bytes())
  def test_authenticated_preflight_reconciles_known_legacy_images_losslessly(self):
    module = _hosts()
    with _TD() as temporary:
      project = Path(temporary) / "consumer"
      core = project / ".chaos-engine"
      core.joinpath("skills/chaos-engine").mkdir(parents=True)
      _wt(core.joinpath("skills/chaos-engine/SKILL.md"), "# C\n")
      old_guard = b"legacy owned guard\n"
      core.joinpath("hooks").mkdir()
      core.joinpath("hooks/guard.py").write_bytes(old_guard)
      _inst1(module, project)
      receipt, _ = module.read_receipt(project)
      after = module.decode_images(receipt["after"], nullable=True)
      persistent_receipt_images = {section: {relative: receipt[section][relative] for relative in module.LIVE_PERSISTENT_PATHS} for section in ("before", "after")}
      current = dict(after)
      current[".agents/skills/README.md"] = b"project README survives\n"
      current["plugins/chaos-engine/hooks/guard.py"] = old_guard
      for relative, key, value in (
          (".codex/hooks.json", "description", "keep Codex metadata"),
          (".grok/hooks/lifecycle.json", "description", "legacy Grok whole document"),
          (".claude/settings.json", "permissions", {"allow": ["Read(*)"]}),
      ):
        document = json.loads(current[relative])
        document[key] = value
        current[relative] = (json.dumps(document, indent=2, sort_keys=True) + "\n").encode()
      for relative in (".mcp.json", ".gemini/settings.json"):
        document = json.loads(current[relative])
        document["mcpServers"]["shaft-memory"] = {"command": "npx", "args": ["--yes", "--package", "@aictx/memory@0.1.55", "--", "memory-mcp", ], "cwd": ".", }
        document["mcpServers"]["mempalace"] = {"command": "mempalace-mcp", "args": [], "cwd": ".", }
        current[relative] = (json.dumps(document, indent=2, sort_keys=True) + "\n").encode()
      current[".codex/config.toml"] = (
          current[".codex/config.toml"]
          + b'\n[mcp_servers.shaft-memory]\ncommand = "npx"\n'
          + b'args = ["--yes", "--package", "@aictx/memory@0.1.55", "--", "memory-mcp"]\n'
          + b'cwd = "."\n\n[mcp_servers.mempalace]\ncommand = "mempalace-mcp"\nargs = []\ncwd = "."\n'
      ).replace(b"\n", b"\r\n")
      current[".memory/events.jsonl"] = b'{"event":"concurrent"}\n'
      current["mempalace.yaml"] = after["mempalace.yaml"] + b"# live state\n"
      for relative, content in current.items():
        if content is None:
          continue
        path = project / relative
        _mk(path.parent)
        path.write_bytes(content)
      snapshot = module.preflight(project)
      self.assertEqual(current, snapshot["images"])
      module.install(project, core_commit="2" * 40, upgrade_snapshot=snapshot)
      upgraded_receipt, _ = module.read_receipt(project)
      self.assertEqual(persistent_receipt_images, {section: {relative: upgraded_receipt[section][relative] for relative in module.LIVE_PERSISTENT_PATHS} for section in ("before", "after")})
      self.assertEqual(current[".memory/events.jsonl"], project.joinpath(".memory/events.jsonl").read_bytes())
      self.assertEqual(current["mempalace.yaml"], project.joinpath("mempalace.yaml").read_bytes())
      self.assertEqual((hooks_root(ROOT) / "guard.py").read_bytes(), project.joinpath("plugins/chaos-engine/hooks/guard.py").read_bytes())
      self.assertEqual("keep Codex metadata", json.loads(project.joinpath(".codex/hooks.json").read_text())["description"])
      self.assertEqual({"allow": ["Read(*)"]}, json.loads(project.joinpath(".claude/settings.json").read_text())["permissions"])
      for relative in (".mcp.json", ".gemini/settings.json"):
        servers = json.loads(project.joinpath(relative).read_text())["mcpServers"]
        self.assertNotIn("shaft-memory", servers)
        self.assertNotIn("mempalace", servers)
      codex = _rt(project.joinpath(".codex/config.toml"))
      self.assertNotIn("[mcp_servers.shaft-memory]", codex)
      self.assertNotIn("[mcp_servers.mempalace]", codex)
  def test_preflight_rejects_an_unknown_reserved_mcp_alias(self):
    module = _hosts()
    with _TD() as temporary:
      project = _consumer(temporary, "# C\n", "utf-8")
      module.install(project)
      path = project / ".mcp.json"
      baseline = _rt(path)
      variants = {"mempalace": {"command": "mempalace-mcp", "args": ["--unrecognized"], "cwd": ".", }, "shaft-memory": {"command": "npx", "args": ["--yes", "--package", "@aictx/memory@0.2.2", "--", "memory-mcp", ], "cwd": ".", }, }
      for name, server in variants.items():
        with self.subTest(name=name):
          document = json.loads(baseline)
          document["mcpServers"][name] = server
          _wt(path, json.dumps(document, indent=2) + "\n")
          with self.assertRaisesRegex(ValueError, "MCP server collision"):
            module.preflight(project)
  def test_preflight_inverts_exact_receipt_mcp_servers_and_legacy_aliases(self):
    module = _hosts()
    memory_args = [".chaos-engine/tool.py", "memory-mcp"]
    palace_args = [".chaos-engine/tool.py", "mempalace-mcp", "--palace", ".chaos-engine-state/mempalace", "--backend", "sqlite_exact", ]
    candidate_servers = {
        "chaosengine-memory": {"command": "python3", "args": memory_args, "commandWindows": "py", "argsWindows": ["-3", *memory_args], "cwd": ".", },
        "chaosengine-mempalace": {"command": "python3", "args": palace_args, "commandWindows": "py", "argsWindows": ["-3", *palace_args], "cwd": ".", "env": dict(module.MEMPALACE_MCP_ENV), },
        "maven-tools-mcp": module.LEGACY_MAVEN_TOOLS_SERVER,
    }
    aliases = {"shaft-memory": {"command": "npx", "args": ["--yes", "--package", "@aictx/memory@0.1.55", "--", "memory-mcp"], "cwd": ".", }, "mempalace": {"command": "mempalace-mcp", "args": [], "cwd": "."}, }
    user_server = {"command": "keep", "args": []}
    for relative in (".mcp.json", ".gemini/settings.json"):
      with self.subTest(route=relative):
        before = _none_map(module)
        document = {"mcpServers": {**candidate_servers, "user-server": user_server}}
        before[relative] = (json.dumps(document, sort_keys=True) + "\n").encode()
        after = dict(before)
        snapshot = _up(module, before, after, dict(after))
        self.assertEqual({"user-server": user_server}, json.loads(snapshot[relative])["mcpServers"])
        current = dict(after)
        document = json.loads(current[relative])
        document["mcpServers"].update(aliases)
        current[relative] = (json.dumps(document, sort_keys=True) + "\n").encode()
        snapshot = _up(module, before, after, current)
        self.assertEqual({"user-server": user_server}, json.loads(snapshot[relative])["mcpServers"])
  def test_preflight_rejects_one_field_mcp_mutations_after_receipt_reconciliation(self):
    module = _hosts()
    servers = {
        "chaosengine-memory": {"command": "python3", "args": [".chaos-engine/tool.py", "memory-mcp"], "cwd": ".", },
        "chaosengine-mempalace": {"command": "python3", "args": [".chaos-engine/tool.py", "mempalace-mcp"], "cwd": ".", },
        "maven-tools-mcp": {"command": "/usr/bin/java", "args": ["-jar", "/user/cache/maven-tools-mcp-3.2.0.jar", "--legacy"], },
        "shaft-memory": {"command": "npx", "args": ["--yes", "--package", "@aictx/memory@0.1.55", "--", "memory-mcp"], "cwd": ".", },
        "mempalace": {"command": "mempalace-mcp", "args": [], "cwd": "."},
    }
    for relative in (".mcp.json", ".gemini/settings.json"):
      for name, server in servers.items():
        with self.subTest(route=relative, server=name):
          before = _none_map(module)
          if name not in {"shaft-memory", "mempalace"}:
            before[relative] = json.dumps({"mcpServers": {name: server}}).encode()
          after = dict(before)
          mutated = {**server, "args": [*server["args"], "--foreign"]}
          current = dict(after)
          current[relative] = json.dumps({"mcpServers": {name: mutated}}).encode()
          with self.assertRaisesRegex(ValueError, f"MCP server collision: {name}"):
            _up(module, before, after, current)
  def test_preflight_inverts_exact_receipt_codex_block_and_rejects_mutation(self):
    module = _hosts()
    before = _none_map(module)
    before[".codex/config.toml"] = module.codex_content(None)
    after = dict(before)
    snapshot = _up(module, before, after, dict(after))
    self.assertEqual(b"", snapshot[".codex/config.toml"])
    current = dict(after)
    current[".codex/config.toml"] = current[".codex/config.toml"].replace(b'"memory-mcp"', b'"memory-mcp-foreign"', 1)
    with self.assertRaisesRegex(ValueError, "Codex configuration collision"):
      _up(module, before, after, current)
  def test_preflight_preserves_foreign_gitignore_changes_outside_owned_block(self):
    module = _hosts()
    before = _none_map(module)
    before[".gitignore"] = b"existing/\n"
    after = dict(before)
    after[".gitignore"] = module.gitignore_content(before[".gitignore"])
    current = dict(after)
    current[".gitignore"] = b"new-foreign/\n" + current[".gitignore"]
    snapshot = _up(module, before, after, current)
    self.assertEqual(b"new-foreign/\nexisting/\n", snapshot[".gitignore"])
  def test_preflight_accepts_stale_receipt_when_plugin_hooks_match_package(self):
    module = _hosts()
    before = _none_map(module)
    after = dict(before)
    current = dict(after)
    for name in ("guard.py", "kernel.py", "launch.js", "lifecycle.py", "matchers.json", "reflection.py"):
      relative = f"plugins/chaos-engine/hooks/{name}"
      after[relative] = f"stale-{name}".encode()
      current[relative] = module.package_hook_bytes(name)
    snapshot = _up(module, before, after, current)
    self.assertIsNone(snapshot["plugins/chaos-engine/hooks/guard.py"])
    self.assertIsNone(snapshot["plugins/chaos-engine/hooks/launch.js"])
  def test_preflight_rejects_foreign_plugin_hook_bytes(self):
    module = _hosts()
    before = _none_map(module)
    after = dict(before)
    current = dict(after)
    current["plugins/chaos-engine/hooks/guard.py"] = b"foreign-guard-bytes\n"
    with self.assertRaisesRegex(ValueError, "host adapter drift detected"):
      _up(module, before, after, current)
  def test_preflight_accepts_orchestrator_adapters_matching_candidate_desired(self):
    module = _hosts()
    before = _none_map(module)
    after = dict(before)
    after[".claude/agents/chaos-engine-orchestrator.md"] = b"stale orchestrator\n"
    after[".codex/agents/chaos-engine-orchestrator.toml"] = b"stale = true\n"
    desired = module.desired_content(before, maven_runtime=None, project_name="proj")
    current = dict(after)
    current[".claude/agents/chaos-engine-orchestrator.md"] = desired[".claude/agents/chaos-engine-orchestrator.md"]
    current[".codex/agents/chaos-engine-orchestrator.toml"] = desired[".codex/agents/chaos-engine-orchestrator.toml"]
    for relative in (".claude/agents/chaos-engine-orchestrator.md", ".codex/agents/chaos-engine-orchestrator.toml"):
      self.assertIn("process-owner-scrum-master.md", desired[relative].decode("utf-8"))
    snapshot = _up(module, before, after, current)
    self.assertIsNone(snapshot[".claude/agents/chaos-engine-orchestrator.md"])
    self.assertIsNone(snapshot[".codex/agents/chaos-engine-orchestrator.toml"])
  def test_preflight_codex_interpreter_spelling_equivalence(self):
    module = _hosts()
    before = _none_map(module)
    managed = Path("/home/user/.local/share/chaos-engine-runtime/uv-tools/mempalace/bin/python")
    after = dict(before)
    after[".codex/config.toml"] = module.codex_content(None)
    def legacy_spelling(interpreter: Path) -> bytes:
      return (
          after[".codex/config.toml"]
          .replace(b'command = "python3"', f'command = "{interpreter}"'.encode())
          .replace(b'commandWindows = "py"', f'commandWindows = "{interpreter}"'.encode())
          .replace(b'argsWindows = ["-3", ', b"argsWindows = [")
      )
    self.assertNotIn(str(managed).encode(), module.codex_content(None, managed_python=managed))
    current = dict(after)
    current[".codex/config.toml"] = legacy_spelling(managed)
    snapshot = _up(module, before, after, current)
    self.assertIsNone(snapshot[".codex/config.toml"])  # #6407: CE-created file stays absent
    mutated = dict(current)
    mutated[".codex/config.toml"] = mutated[".codex/config.toml"].replace(b'"memory-mcp"', b'"memory-mcp-foreign"', 1)
    with self.assertRaisesRegex(ValueError, "Codex configuration collision"):
      _up(module, before, after, mutated)
    foreign = dict(after)
    foreign[".codex/config.toml"] = legacy_spelling(Path("/tmp/evil-python"))
    with self.assertRaisesRegex(ValueError, "Codex configuration collision"):
      _up(module, before, after, foreign)
  def test_preflight_rejects_foreign_role_adapter_bytes(self):
    module = _hosts()
    before = _none_map(module)
    after = dict(before)
    after[".claude/agents/chaos-engine-implementer.md"] = b"stale implementer\n"
    current = dict(after)
    current[".claude/agents/chaos-engine-implementer.md"] = b"foreign-role-adapter\n"
    with self.assertRaisesRegex(ValueError, "host adapter drift detected"):
      _up(module, before, after, current)
  def test_tool_launcher_rejects_legacy_flat_runtime_without_active_pointer(self):
    module = _tool()
    with _TD() as temporary:
      project = Path(temporary) / "legacy project"
      core = project / ".chaos-engine"
      runtime = project / ".chaos-engine-runtime"
      core.mkdir(parents=True)
      runtime.joinpath("bin").mkdir(parents=True)
      command = runtime / "bin" / ("graphify.exe" if os.name == "nt" else "graphify")
      _wt(command, "tool\n")
      with self.assertRaisesRegex(ValueError, "dependency controller"):
        module.resolve_command(core, "graphify")
  def test_tool_launcher_suppresses_runtime_bytecode_caches(self):
    module = _tool()
    with _TDP() as project:
      core = project / ".chaos-engine"
      runtime = project / ".chaos-engine-runtime/bin"
      core.mkdir()
      runtime.mkdir(parents=True)
      command = runtime / ("mempalace.exe" if os.name == "nt" else "mempalace")
      _wt(command, "tool\n")
      with mock.patch.object(module.sys, "argv", ["tool.py", "mempalace", "status"]):
        with mock.patch.object(module, "shared_project_root", return_value=project), mock.patch.object(module, "resolve_command", return_value=[str(command)]):
          completed = mock.Mock(returncode=0, stdout="", stderr="")
          with mock.patch.object(module.subprocess, "run", return_value=completed) as run:
            self.assertEqual(0, module.main())
      self.assertEqual("1", run.call_args.kwargs["env"]["PYTHONDONTWRITEBYTECODE"])
class HostReceiptImageTest(unittest.TestCase):
  def test_decode_images_keeps_receipt_keys_when_live_inventory_shrinks(self) -> None:
    hosts = _hosts()
    recorded = {path: None for path in hosts.managed_paths()}
    payload = hosts.encode_images(recorded)
    shrunk = hosts.LEGACY_MANAGED_PATHS
    self.assertLess(len(shrunk), len(recorded))
    with mock.patch.object(hosts, "managed_paths", return_value=shrunk):
      try:
        decoded = hosts.decode_images(payload, nullable=True)
      except ValueError as error:
        self.fail(f"receipt-owned keys were rejected after inventory shrink: {error}")
    self.assertEqual(decoded, recorded)
  def test_decode_images_rejects_an_escaped_receipt_path(self) -> None:
    hosts = _hosts()
    payload = hosts.encode_images({path: None for path in hosts.LEGACY_MANAGED_PATHS})
    payload["../secret"] = None
    with self.assertRaisesRegex(ValueError, "unsafe receipt path"):
      hosts.decode_images(payload, nullable=True)
class CompanionPinTest(unittest.TestCase):
  def test_checked_in_blobs_match_pin_digests(self) -> None:
    pins = (vendor_root(ROOT) / "caveman/PIN.json", vendor_root(ROOT) / "ponytail/PIN.json", vendor_root(ROOT) / "icm-architect/PIN.json")
    for pin_path in pins:
      with self.subTest(pin=pin_path.as_posix()):
        pin = json.loads(_rt(pin_path))
        files = pin["files"]
        self.assertTrue(files)
        root = pin_path.parent
        listed = set(files)
        on_disk = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file() and path.name not in {"PIN.json", "INVENTORY.md"}}
        self.assertEqual(listed, on_disk)
        for relative, expected in files.items():
          digest = hashlib.sha256((root / relative).read_bytes()).hexdigest()
          self.assertEqual(digest, expected, relative)
  def test_entrypoint_does_not_restate_vendor_skill_bodies(self) -> None:
    entrypoint = _rt(skills_root(ROOT) / "chaos-engine/SKILL.md")
    caveman = _rt(vendor_root(ROOT) / "caveman/skills/caveman/SKILL.md")
    ponytail = _rt(vendor_root(ROOT) / "ponytail/skills/ponytail/SKILL.md")
    self.assertIn("Respond terse like smart caveman", caveman)
    self.assertIn("You are a lazy senior developer", ponytail)
    self.assertNotIn("Respond terse like smart caveman", entrypoint)
    self.assertNotIn("You are a lazy senior developer", entrypoint)
    self.assertNotIn("@caveman-ai/cli", entrypoint)
class ClientCommandNoneOutputTest(unittest.TestCase):
  """#6975: Windows returned stdout None and json.loads(None) failed activation."""
  def test_none_stdout_is_text_and_invalid_json_names_the_command(self):
    hosts = _hosts()
    def runner(*_args, **kwargs):
      self.assertEqual("utf-8", kwargs.get("encoding"))
      return subprocess.CompletedProcess(_args[0], 0, stdout=None, stderr=None)
    result = hosts.client_command("claude", ["plugin", "list"], Path("."), runner=runner)
    self.assertEqual("", result.stdout)
    with self.assertRaisesRegex(RuntimeError, r"`claude plugin list --json` returned invalid JSON"):
      hosts.client_json("claude", ["plugin", "list", "--json"], Path("."), runner=runner)
class TokenEconomyWave2HostsParityTest(unittest.TestCase):
  """#6178 / #6179 parity rows."""
  @classmethod
  def setUpClass(cls):
    cls.hosts = _hosts()
  def test_ce_pointer_loads_once_on_every_host(self):
    self.assertEqual(b"@AGENTS.md\n", self.hosts.claude_pointer_bytes())
    self.assertEqual({"grok-bot", "independent-bot", "openbot"}, set(self.hosts.INSTRUCTION_ONLY_HOSTS))
    agents = _rt(ROOT / "AGENTS.md")
    self.assertIn("Read one, never both.", agents)
    self.assertNotIn("Read one of those", agents)
    self.assertIn("or `harness/skills/chaos-engine/SKILL.md`", agents)
  def test_hook_documents_use_portable_interpreters(self):
    managed = Path("/opt/example/python3")
    run_sh = _rt(hooks_root(ROOT) / "run.sh")
    self.assertIn("python3", run_sh)
    for host in ("claude", "codex", "grok", "copilot"):
      with self.subTest(host=host):
        document = self.hosts.lifecycle_hooks_document(host, managed_python=managed).decode("utf-8")
        self.assertNotIn(str(managed), document)
        self.assertIn(self.hosts.HOOK_RUN_SH, document)
class Ws3HostSliceTest(unittest.TestCase):
  def test_posix_centralized_wording_and_light_preference(self):
    module = _hosts()
    detail = module.centralized_mempalace_status()["detail"]
    if os.name == "nt":
      self.assertIn("py -3 scripts/agents/knowledge_stores.py status", detail)
    else:
      self.assertIn("python3 scripts/agents/knowledge_stores.py status", detail)
      self.assertNotIn("py -3", detail)
    self.assertEqual([".chaos-engine/tool.py", "mempalace-mcp"], module.mempalace_mcp_arguments(None))
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_WITH_MCP": "1"}):
      self.assertEqual(("--mcp", "light"), module.mempalace_mcp_light_preference(None))
      self.assertEqual([".chaos-engine/tool.py", "mempalace-mcp"], module.mempalace_mcp_arguments(None))
    with mock.patch.dict(os.environ, {}, clear=False):
      os.environ.pop("CHAOS_ENGINE_WITH_MCP", None)
      self.assertEqual((), module.mempalace_mcp_light_preference(None))
  def test_legacy_sidecars_and_external_palace_do_not_create_a_local_dir(self):
    module = _hosts()
    with _TD() as temporary:
      project = Path(temporary) / "proj"
      project.mkdir()
      palace = project / ".chaos-engine-state" / "mempalace"
      palace.mkdir(parents=True)
      create_sqlite_exact_state(palace / "sqlite_exact.sqlite3")
      _wt(palace / "documentation-pages.json", "{}\n")
      _wt(palace / ".chaos-engine-source-revision.json", "{}\n")
      self.assertEqual("healthy", module.mempalace_directory_status(palace)["status"])
      pages, revision = module.mempalace_sidecar_paths(palace)
      self.assertEqual(palace.parent / "mempalace-documentation-pages.json", pages)
      self.assertEqual(palace.parent / "mempalace-source-revision.json", revision)
      outside = Path(temporary) / "shared"
      outside.mkdir()
      create_sqlite_exact_state(outside / "sqlite_exact.sqlite3")
      fresh = Path(temporary) / "fresh"
      fresh.mkdir()
      (fresh / ".git").mkdir()
      with mock.patch.dict(os.environ, {"CHAOS_ENGINE_MEMPALACE": str(outside)}):
        state = module.mempalace_runtime_status(fresh)
        self.assertEqual("healthy", state["status"])
        module.initialize_mempalace_runtime(fresh)
      self.assertFalse((fresh / ".chaos-engine-state" / "mempalace").exists())
  def test_windows_mcp_python_warning_is_advisory(self):
    module = _hosts()
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_WITH_MCP": "1"}):
      missing = module.windows_mcp_python_warning(platform_name="nt", finder=lambda _name: None)
      self.assertEqual("sync-advisory", missing["status"])
      self.assertEqual("advisory", missing["taskImpact"])
      self.assertIn("py-missing", missing["reason"])
      stub = module.windows_mcp_python_warning(platform_name="nt", finder=lambda _name: r"C:\Users\dev\AppData\Local\Microsoft\WindowsApps\python3.exe")
      self.assertIn("windows-store-stub", stub["reason"])
      self.assertIsNone(module.windows_mcp_python_warning(platform_name="posix", finder=lambda _name: None))
    with mock.patch.dict(os.environ, {}, clear=False):
      os.environ.pop("CHAOS_ENGINE_WITH_MCP", None)
      self.assertIsNone(module.windows_mcp_python_warning(platform_name="nt", finder=lambda _name: None))
  def test_testing_rules_use_plan_scopes(self):
    module = _hosts()
    copilot = module.testing_rule_text(".github/instructions/testing.instructions.md")
    claude = module.testing_rule_text(".claude/rules/testing.md")
    cursor = module.testing_rule_text(".cursor/rules/testing.mdc")
    self.assertIn('applyTo: "tests/**,src/test/**,*test*.*"', copilot)
    self.assertIn('  - "tests/**"', claude)
    self.assertIn('  - "src/test/**"', claude)
    self.assertIn('  - "*test*.*"', claude)
    self.assertIn('globs: "tests/**,src/test/**,*test*.*"', cursor)
    self.assertIn("invalid partition", copilot)
    self.assertIn(".chaos-engine/references/test-design.md", claude)
if __name__ == "__main__":
  unittest.main()
