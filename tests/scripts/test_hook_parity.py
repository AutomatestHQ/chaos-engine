"""Hook parity: pins, Cursor and Antigravity rendering, OpenCode bridge, trace."""
from __future__ import annotations
import importlib.util, io, json, os, re, shutil, subprocess, sys, textwrap, unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
  sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root, references_root, runtime_root  # noqa: E402
from tests.support.io_helpers import _TD, _mk, _rt, _wt  # noqa: E402
_PRE, _POST, _HEN, _CE, _HK = "PreToolUse", "PostToolUse", "hook_event_name", ".chaos-engine", "hooks"
_LP, _GP, _LJ, _TN, _TI, _CMD = "launch.py", "guard.py", "launch.js", "tool_name", "tool_input", "command"
_SID, _DEC, _AGY, _CUR = "session_id", "decision", "antigravity", "cursor"
_CID, _RCID, _PSID, _INST, _U8 = "conversationId", "rootConversationId", "parent_session_id", "# install\n", "utf-8"
_PB = json.dumps({_HEN: _PRE, _TN: "Bash"})
_ALLOW_G = 'import json; print(json.dumps({"decision": "allow"}))\n'
def load(path: Path, name: str):
  spec = importlib.util.spec_from_file_location(name, path)
  if spec is None or spec.loader is None:
    raise RuntimeError(f"cannot load {path}")
  module = importlib.util.module_from_spec(spec)
  sys.modules[name] = module
  spec.loader.exec_module(module)
  return module
def _mk_hk(proj: Path, guard: str | None = None, install: bool = True) -> Path:
  hd = proj / _CE / _HK
  _mk(hd)
  if install: _wt(proj / _CE / "install.py", _INST)
  if guard is not None: _wt(hd / _GP, guard)
  return hd
def _node(tc: unittest.TestCase) -> str:
  n = shutil.which("node")
  if n is None: tc.skipTest("node is not installed")
  return n
def _run(argv, inp, cwd, env=None, text=True, timeout=None):
  return subprocess.run(argv, input=inp, capture_output=True, text=text, cwd=cwd, env=env, check=False, timeout=timeout)
def _hr(name: str) -> str: return str(hooks_root(ROOT) / name)
def _rd_u(p: Path) -> str: return p.read_text(encoding=_U8)
def _ev(name, tool, ti=None, **kw):
  d = {_HEN: name, _TN: tool}
  if ti is not None: d[_TI] = ti
  d.update(kw)
  return json.dumps(d)
def _prep_symlink(proj: Path) -> Path:
  hd = _mk_hk(proj)
  rg = proj / "real_guard.py"
  _wt(rg, _ALLOW_G)
  (hd / _GP).symlink_to(rg)
  return proj
def _prep_bom(proj: Path) -> Path:
  gl = proj / "guard.log"
  _mk_hk(proj, f'import json, sys; raw=sys.stdin.read(); open({str(gl)!r},"w",encoding="utf-8").write(raw); print(json.dumps({{"decision":"allow"}}))')
  return gl
def _prep_path_guard(proj: Path) -> Path:
  gl = proj / "guard.log"
  _mk_hk(proj, f'import json, sys, os; open({str(gl)!r},"w",encoding="utf-8").write(os.environ.get("PATH",""))')
  return gl
def require_homedir_local_bin(): return str(Path.home()) + "/.local/bin"
class HookParityTests(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.kernel = load(hooks_root(ROOT) / "kernel.py", "ce_hook_parity_kernel")
    cls.surfaces = load(runtime_root(ROOT) / "hook_surfaces.py", "ce_hook_parity_surfaces")
    cls.hosts = load(runtime_root(ROOT) / "hosts.py", "ce_hook_parity_hosts")
    cls.guard = load(hooks_root(ROOT) / _GP, "ce_hook_parity_guard")
    cls.launch = load(hooks_root(ROOT) / _LP, "ce_hook_parity_launch")
  def test_cursor_native_payload_normalizes_and_renders_deny_fields(self):
    ev = self.kernel.normalize_event({_HEN: "preToolUse", "conversation_id": "conv", "tool_call_id": "call-1", _TN: "Shell", _TI: {_CMD: "git status"}}, _CUR)
    self.assertEqual(_PRE, ev.name)
    self.assertEqual("conv", ev.session_id)
    self.assertEqual("call-1", ev.tool_call_id)
    self.assertEqual({"permission": "deny", "user_message": "no", "agent_message": "no"}, self.kernel.adapt_hook_output({_DEC: "block", "reason": "no"}, _PRE, _CUR))
    self.assertEqual({"continue": False, "user_message": "hold"}, self.kernel.adapt_hook_output({_DEC: "block", "reason": "hold"}, "UserPromptSubmit", _CUR))
    stop = self.kernel.adapt_hook_output({_DEC: "block", "reason": "finish"}, "Stop", _CUR)
    self.assertEqual("finish", stop["followup_message"])
    self.assertIn("additional_context", stop)
  def test_cursor_document_fail_closed_on_three_events(self):
    doc = self.surfaces.cursor_hooks_document()
    self.assertEqual(1, doc["version"])
    closed = {"preToolUse", "beforeShellExecution", "beforeReadFile"}
    expected = {"sessionStart", "beforeSubmitPrompt", "preToolUse", "postToolUse", "postToolUseFailure", "subagentStart", "subagentStop", "stop", "preCompact", "sessionEnd", "beforeShellExecution", "afterShellExecution", "beforeMCPExecution", "afterMCPExecution", "beforeReadFile", "afterFileEdit", "beforeTabFileRead", "afterTabFileEdit", "afterAgentResponse", "afterAgentThought", "workspaceOpen"}
    self.assertEqual(expected, set(doc[_HK]))
    for event, entries in doc[_HK].items():
      e0 = entries[0]
      self.assertIn("hooks/run.", e0[_CMD])
      self.assertEqual(30, e0["timeout"])
      self.assertNotEqual("http", e0.get("type"))
      self.assertLessEqual(len(e0[_CMD]), self.hosts.HOOK_COMMAND_MAX_CHARS)
      if event in closed: self.assertTrue(e0["failClosed"])
      else: self.assertNotIn("failClosed", e0)
  def test_antigravity_shapes_are_not_swapped_and_deny_is_json(self):
    spec = self.surfaces.antigravity_hooks_document()["chaos-engine"]
    for event in (_PRE, _POST):
      self.assertIn("matcher", spec[event][0])
      self.assertIn(_HK, spec[event][0])
    for event in ("SessionStart", "PreInvocation", "PostInvocation", "Stop"):
      self.assertNotIn("matcher", spec[event][0])
      self.assertEqual(_CMD, spec[event][0]["type"])
      self.assertEqual(1, len(spec[event]))
    self.assertEqual(set(spec["SessionStart"][0]), set(spec["PostInvocation"][0]))
    obs = self.kernel.adapt_hook_output({_DEC: "block", "reason": "no"}, "PostInvocation", _AGY)
    self.assertEqual({}, obs)
    self.assertNotIn("terminationBehavior", obs)
    self.assertNotIn(_DEC, obs)
    self.assertEqual({_DEC: "deny", "reason": "no"}, self.kernel.adapt_hook_output({_DEC: "block", "reason": "no"}, _PRE, _AGY))
    self.assertEqual({_DEC: "continue", "reason": "keep going"}, self.kernel.adapt_hook_output({_DEC: "block", "reason": "keep going"}, "Stop", _AGY))
  def test_antigravity_guard_process_exit_is_zero(self):
    env = {**os.environ, "CHAOS_ENGINE_HOST": _AGY}
    cp = _run([sys.executable, _hr(_GP)], _ev(_PRE, "Bash", {_CMD: "rm -rf /"}), None, env)
    self.assertEqual(0, cp.returncode, cp.stderr)
    self.assertEqual("deny", json.loads(cp.stdout)[_DEC])
  def test_trace_is_off_by_default_and_one_line_when_set(self):
    secret = "SECRET-PROMPT-VALUE"
    payload = json.dumps({_HEN: "preToolUse", "conversation_id": "sess-9", "tool_call_id": "call-9", "prompt": secret, _TI: {_CMD: secret}})
    with _TD() as tmp:
      proj = Path(tmp)
      env = os.environ.copy()
      env.pop("CE_HOOK_TRACE", None)
      _run([sys.executable, _hr(_LP), _CUR], payload, proj, env)
      self.assertFalse((proj / "unset.log").exists())
      trace = proj / "trace.log"
      env["CE_HOOK_TRACE"] = str(trace)
      _run([sys.executable, _hr(_LP), _CUR], payload, proj, env)
      lines = _rt(trace).splitlines()
      self.assertEqual(1, len(lines))
      self.assertNotIn(secret, lines[0])
      host, event, session, tool_call, pid, *tid = lines[0].split("\t")
      self.assertEqual("T0", tid[0])
      self.assertEqual(_CUR, host)
      self.assertEqual("preToolUse", event)
      self.assertEqual("sess-9", session)
      self.assertEqual("call-9", tool_call)
      self.assertTrue(pid.isdigit())
  def test_opencode_plugin_denies_allows_and_does_not_hang(self):
    matrix = _rd_u(references_root(ROOT) / "host-parity-matrix.md")
    gap = next(l for l in matrix.splitlines() if l.startswith("| GAP-OPENCODE-HOOKS |"))
    self.assertNotIn("six V1 names", gap)
    self.assertIn("tool.execute.before, tool.execute.after, session.created, and session.idle are not registered", gap)
    official = next(l for l in matrix.splitlines() if l.startswith("| OpenCode |"))
    cells = [c.strip() for c in official.strip().strip("|").split("|")]
    reg = [p.strip() for p in cells[2].split(",")]
    omitted = [p.strip() for p in cells[3].split(",")]
    self.assertIn("execute.before", reg)
    self.assertIn("execute.after", reg)
    self.assertEqual(["tool.execute.before", "tool.execute.after", "session.created", "session.idle"], omitted)
    source = self.surfaces.opencode_plugin_source()
    for name in self.surfaces.OPENCODE_NATIVE_EVENTS:
      self.assertIn(name, source)
      self.assertNotIn(name, self.hosts.REQUIRED_HOOK_EVENTS)
    for banned in ("tool.execute.before", "tool.execute.after", "session.created", "session.idle", '"execute.before":', '"execute.after":', "chaos-engine-receipt.js", "plugin-adapters"):
      self.assertNotIn(banned, source)
    self.assertIn('ctx.tool.hook("execute.before"', source)
    self.assertIn('ctx.tool.hook("execute.after"', source)
    self.assertIn('ctx.session.hook("prompt"', source)
    self.assertIn("Plugin.define", source)
    cap = self.kernel.HOST_CAPABILITIES["opencode"]
    self.assertFalse(cap.process_exit2_honored)
    self.assertEqual({"execute.before": _PRE, "prompt": "UserPromptSubmit", "execute.after": _POST}, dict(cap.event_aliases))
    node = _node(self)
    with _TD() as tmp:
      root = Path(tmp)
      fake = textwrap.dedent("""\
        import json, os, sys, threading
        mode = os.environ.get("FAKE_GUARD", "allow")
        open(os.environ["FAKE_STDIN"], "w", encoding="utf-8").write(sys.stdin.read())
        if mode == "sleep": threading.Event().wait()
        if mode == "crash": sys.exit(2)
        if mode == "empty": sys.exit(0)
        if mode in {"deny", "split-deny", "prompt-deny", "after-deny"}:
          print(json.dumps({"decision": "block", "reason": "nope"}), flush=True); sys.exit(2)
        if mode == "bad": print("not-json", flush=True); sys.exit(2)
        print(json.dumps({"decision": "allow", "additionalContext": "note"} if mode == "prompt-extra" else {"decision": "allow"}))
        """)
      driver = textwrap.dedent("""\
        import plugin from "./plugin.js";
        function domain() { const hooks = {}; return { hooks, async hook(name, fn) { hooks[name] = fn; } }; }
        const session = domain(), tool = domain(), permission = domain(), shell = domain();
        await plugin.setup({ location: { directory: process.cwd() }, session, tool, permission, shell });
        const mode = process.argv[2];
        const expected = {
          session: ["prompt", "context", "compaction", "generate", "title", "experimental.model.resolve", "model.request", "http.request", "http.response", "experimental.ws.handshake", "experimental.ws.send", "experimental.ws.receive", "retry", "fork"],
          tool: ["execute.before", "execute.after"],
          permission: ["evaluate"],
          shell: ["create.before"],
        };
        const domains = { session, tool, permission, shell };
        for (const [b, names] of Object.entries(expected))
          for (const n of names)
            if (typeof domains[b].hooks[n] !== "function") throw new Error("missing " + b + " " + n);
        for (const banned of ["tool.execute.before", "tool.execute.after", "session.created", "session.idle"])
          if (session.hooks[banned] || tool.hooks[banned] || permission.hooks[banned] || shell.hooks[banned])
            throw new Error("v1 registered " + banned);
        if (mode === "register") { console.log("registered-ok"); process.exit(0); }
        try {
          if (mode === "split" || mode === "split-deny") {
            await tool.hooks["execute.before"]({ tool: "bash", sessionID: "ses-split", callID: "call-split", input: { command: "printf hi" } });
            console.log("allowed");
          } else if (mode === "args") {
            await tool.hooks["execute.before"]({ tool: "bash", sessionID: "ses-args", callID: "call-args", args: { command: "printf args" } });
            console.log("allowed");
          } else if (mode === "prompt-extra" || mode === "prompt-deny") {
            const event = { prompt: { text: "hello" }, sessionID: "ses-p" };
            await session.hooks.prompt(event);
            console.log("prompt:" + JSON.stringify(event.prompt.text));
          } else if (mode === "after" || mode === "after-deny") {
            await tool.hooks["execute.after"]({ tool: "bash", sessionID: "ses-a", callID: "call-a", input: { command: "printf hidden" }, result: { stdout: "AKIAIOSFODNN7EXAMPLE", stderr: "" } });
            console.log("after-ok");
          } else {
            await tool.hooks["execute.before"]({ tool: "bash", input: { command: "true" } });
            console.log("allowed");
          }
        } catch (error) { console.log("threw:" + error.message); }
        """)
      def prepare(d: Path) -> None:
        _wt(d / "package.json", '{"type":"module"}\n')
        _wt(d / "plugin.js", source)
        stub = d / "node_modules" / "@opencode" / "plugin"
        _mk(stub)
        _wt(stub / "package.json", '{"type":"module","main":"index.js"}\n')
        _wt(stub / "index.js", "export const Plugin = { define(definition) { return definition; } };\n")
        _wt(d / "driver.mjs", driver)
      prepare(root)
      def run(mode: str, timeout_ms: str | None = None):
        hd = _mk_hk(root, install=False)
        _wt(hd / _LP, fake)
        env = {**os.environ, "FAKE_GUARD": mode, "FAKE_STDIN": str(root / "stdin.txt"), "CE_OPENCODE_PYTHON": sys.executable}
        if timeout_ms: env["CE_OPENCODE_GUARD_TIMEOUT_MS"] = timeout_ms
        return _run([node, str(root / "driver.mjs"), mode], None, root, env, timeout=30 if mode == "register" else 10)
      def rec(): return json.loads(_rd_u(root / "stdin.txt"))
      registered = run("register")
      self.assertIn("registered-ok", registered.stdout, registered.stderr)
      allowed = run("allow")
      self.assertIn("allowed", allowed.stdout, allowed.stderr)
      self.assertEqual(_PRE, rec()[_HEN])
      split = run("split")
      self.assertIn("allowed", split.stdout, split.stderr)
      sr = rec()
      self.assertEqual({_CMD: "printf hi"}, sr[_TI])
      self.assertEqual("ses-split", sr[_SID])
      self.assertEqual("call-split", sr["tool_use_id"])
      self.assertLess(len("ses-split"), 16)
      self.assertLess(len("call-split"), 16)
      am = run("args")
      self.assertIn("allowed", am.stdout, am.stderr)
      ar = rec()
      self.assertEqual({_CMD: "printf args"}, ar[_TI])
      self.assertEqual("ses-args", ar[_SID])
      self.assertEqual("call-args", ar["tool_use_id"])
      split_deny = run("split-deny")
      self.assertIn("threw:nope", split_deny.stdout, split_deny.stderr)
      denied = run("deny")
      self.assertIn("threw:nope", denied.stdout, denied.stderr)
      crashed = run("crash")
      self.assertIn("threw:", crashed.stdout, crashed.stderr)
      self.assertNotIn("allowed", crashed.stdout)
      self.assertIn("invalid JSON", crashed.stdout)
      blank = run("empty")
      self.assertIn("threw:", blank.stdout, blank.stderr)
      self.assertNotIn("allowed", blank.stdout)
      self.assertIn("invalid JSON", blank.stdout)
      garbage = run("bad")
      self.assertIn("threw:", garbage.stdout, garbage.stderr)
      self.assertNotIn("allowed", garbage.stdout)
      self.assertIn("invalid JSON", garbage.stdout)
      pe = run("prompt-extra")
      self.assertIn('prompt:"hello\\nnote"', pe.stdout, pe.stderr)
      self.assertNotIn("threw:", pe.stdout)
      pr = rec()
      self.assertEqual("UserPromptSubmit", pr[_HEN])
      self.assertEqual("hello", pr["prompt"])
      self.assertEqual("ses-p", pr[_SID])
      pd = run("prompt-deny")
      self.assertIn('prompt:"hello"', pd.stdout, pd.stderr)
      self.assertNotIn("threw:", pd.stdout)
      ad = run("after-deny")
      self.assertIn("after-ok", ad.stdout, ad.stderr)
      self.assertNotIn("threw:", ad.stdout)
      afr = rec()
      self.assertEqual(_POST, afr[_HEN])
      self.assertIn("AKIAIOSFODNN7EXAMPLE", str(afr["tool_response"]))
      em = {**os.environ, "CE_OPENCODE_PYTHON": str(root / "missing-python"), "CE_OPENCODE_GUARD_TIMEOUT_MS": "200", "FAKE_STDIN": str(root / "stdin.txt")}
      quick = _run([node, str(root / "driver.mjs"), "allow"], None, root, em, timeout=5)
      self.assertIn("threw:", quick.stdout, quick.stderr)
      self.assertIn("Python", quick.stdout)
      timed = run("sleep", timeout_ms="50")
      self.assertIn("threw:", timed.stdout, timed.stderr)
      self.assertIn("timed out", timed.stdout)
      bare = root / "bare"
      bare.mkdir()
      prepare(bare)
      benv = {**os.environ, "CE_OPENCODE_PYTHON": sys.executable}
      benv.pop("FAKE_GUARD", None)
      ml = _run([node, str(bare / "driver.mjs"), "allow"], None, bare, benv, timeout=15)
      self.assertIn("threw:", ml.stdout, ml.stderr)
      self.assertIn("invalid JSON", ml.stdout)
      self.assertNotIn("allowed", ml.stdout)
  def test_multi_source_hook_documents_and_user_layer_deferral_trace(self):
    def _has_runner(text: object) -> bool:
      s = str(text or "")
      return any(m in s for m in ("hooks/launch.py", "hooks/run.sh", "hooks/run.ps1", "hooks/run.py"))
    for event, entries in self.surfaces.cursor_hooks_document()[_HK].items():
      le = [e for e in entries if isinstance(e, dict) and _has_runner(e.get(_CMD, ""))]
      self.assertEqual(1, len(le), f"cursor {event}: {entries}")
    for event, entries in self.surfaces.antigravity_hooks_document()["chaos-engine"].items():
      if event in self.surfaces.ANTIGRAVITY_MATCHER_EVENTS:
        cmds = [h.get(_CMD, "") for g in entries if isinstance(g, dict) for h in g.get(_HK, []) if isinstance(h, dict)]
      else:
        cmds = [h.get(_CMD, "") for h in entries if isinstance(h, dict)]
      self.assertEqual(1, len([c for c in cmds if _has_runner(c)]), f"antigravity {event}: {entries}")
    for host_name in ("claude", "grok"):
      doc = json.loads(self.hosts.lifecycle_hooks_document(host_name).decode(_U8))
      for event, groups in doc[_HK].items():
        cmds = [h.get(_CMD, "") for g in groups if isinstance(g, dict) for h in g.get(_HK, []) if isinstance(h, dict)]
        self.assertEqual(1, len([c for c in cmds if _has_runner(c)]), f"{host_name} {event}: {groups}")
    for event, entries in json.loads(self.hosts.copilot_hooks_document().decode(_U8))[_HK].items():
      le = [e for e in entries if isinstance(e, dict) and _has_runner(e.get("bash", ""))]
      self.assertEqual(1, len(le), f"copilot {event}: {entries}")
    with _TD() as tmp:
      proj = Path(tmp)
      hits = proj / "guard-hits.log"
      hd = _mk_hk(proj, textwrap.dedent(f"""\
        import json, sys
        raw = sys.stdin.read()
        with open({str(hits)!r}, "a", encoding="utf-8") as fh: fh.write(raw.strip() + "\\n")
        print(json.dumps({{"decision": "allow"}}))
        """))
      _wt(hd / ".layer", "project\n")
      sdir = proj / ".chaos-engine-state" / "sessions"
      _mk(sdir)
      _wt(sdir / "sess-108.layer", "project\n")
      payload = _ev(_PRE, "Bash", {_CMD: "git status"}, session_id="sess-108", tool_use_id="call-108", cwd=str(proj))
      benv = os.environ.copy()
      for k in ("GROK_HOOK_EVENT", "CLAUDE_CODE_ENTRYPOINT", "CURSOR_TRACE_ID"): benv.pop(k, None)
      benv["CE_HOOK_TRACE"] = str(proj / "project-trace.log")
      pr = _run([sys.executable, _hr(_LP), "claude", _PRE], payload, proj, benv)
      self.assertEqual(0, pr.returncode, pr.stderr)
      self.assertEqual({_DEC: "allow"}, json.loads(pr.stdout))
      self.assertEqual(1, len(_rt(proj / "project-trace.log").splitlines()))
      self.assertEqual(1, len(_rt(hits).splitlines()))
      ur = _run([sys.executable, _hr(_LP), "claude", _PRE, "--layer", "user"], payload, proj, benv)
      self.assertEqual(0, ur.returncode, ur.stderr)
      self.assertEqual("", ur.stdout.strip())
      self.assertEqual(1, len(_rt(hits).splitlines()))
      for ek, ev_ in (("GROK_HOOK_EVENT", _PRE), ("CURSOR_TRACE_ID", "trace-1")):
        fp = _ev(_PRE, "Bash", {_CMD: "git status"}, session_id="sess-unmarked", tool_use_id="call-foreign", cwd=str(proj))
        fr = _run([sys.executable, _hr(_LP), "claude", _PRE, "--layer", "user"], fp, proj, {**benv, ek: ev_})
        self.assertEqual(0, fr.returncode, fr.stderr)
        self.assertEqual("", fr.stdout.strip())
        self.assertEqual(1, len(_rt(hits).splitlines()))
    cp = self.kernel.normalize_event({_HEN: "preToolUse", "conversation_id": "conv-106", "tool_call_id": "tc-106", _TN: "Shell", _TI: {_CMD: "echo ok"}}, _CUR)
    self.assertEqual(_PRE, cp.name)
    self.assertEqual("conv-106", cp.session_id)
    self.assertEqual("tc-106", cp.tool_call_id)
    self.assertEqual({"permission": "deny", "user_message": "blocked", "agent_message": "blocked"}, self.kernel.adapt_hook_output({_DEC: "block", "reason": "blocked"}, _PRE, _CUR))
    self.assertEqual("Stop", self.kernel.normalize_event({_HEN: "stop", "conversation_id": "conv-106"}, _CUR).name)
    rs = self.kernel.adapt_hook_output({_DEC: "block", "reason": "continue working"}, "Stop", _CUR)
    self.assertEqual("continue working", rs["followup_message"])
    self.assertIn("additional_context", rs)
  def test_cursor_shell_strreplace_and_multiedit_reach_the_guard(self):
    """Cursor Shell and edit tools must not be matcher-short-circuited."""
    lp = hooks_root(ROOT) / _LP
    payloads = (
      (_PRE, "Shell", {_CMD: "rm -rf /tmp/nope"}),
      (_POST, "Shell", {_CMD: "rm -rf /tmp/nope"}),
      (_PRE, "StrReplace", {"path": "a.py", "old_string": "a", "new_string": "b"}),
      (_POST, "StrReplace", {"path": "a.py", "old_string": "a", "new_string": "b"}),
      (_PRE, "MultiEdit", {"path": "a.py", "replacements": []}),
      (_POST, "MultiEdit", {"path": "a.py", "replacements": []}),
    )
    for event, tool, ti in payloads:
      with self.subTest(event=event, tool=tool):
        data = _ev(event, tool, ti)
        self.assertEqual(data, self.launch.apply_matchers(lp, data, event))
  def test_mutation_aliases_are_accepted_by_matchers(self):
    policy = json.loads(_rd_u(hooks_root(ROOT) / "matchers.json"))
    for bucket in ("preventive", "observational"):
      pat = re.compile("(?:" + "|".join(policy[bucket]) + ")", re.I)
      for raw, canon in self.kernel.TOOL_ALIASES.items():
        if canon not in {"Write", "Edit", "apply_patch", "PowerShell", "Bash"}: continue
        with self.subTest(bucket=bucket, raw=raw, canonical=canon):
          self.assertIsNotNone(pat.fullmatch(raw), raw)
  def test_claude_pretooluse_callback_exception_fails_closed(self):
    lc = load(hooks_root(ROOT) / "lifecycle.py", "ce_hook_parity_lifecycle_closed")
    def boom(_event, _host): raise RuntimeError("boom")
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
      code = lc.run_hook_protocol(_ev(_PRE, "Bash", {_CMD: "true"}), {_PRE: boom}, host_for_input=lambda _r: "claude", adapt_output=self.kernel.adapt_hook_output)
    self.assertEqual(2, code)
    self.assertEqual("", out.getvalue().strip())
    rendered = [l for l in err.getvalue().splitlines() if l.strip().startswith("{")]
    self.assertTrue(rendered, err.getvalue())
    p = json.loads(rendered[-1])
    self.assertEqual("block", p.get(_DEC))
    self.assertEqual(lc.HOOK_PROTOCOL_ERROR, p.get("reason"))
  def test_symlinked_guard_is_refused_in_launch_py(self):
    """launch.py must deny when the guard file is a symlink."""
    with _TD() as tmp:
      proj = _prep_symlink(Path(tmp))
      res = _run([sys.executable, _hr(_LP), "claude"], _PB, proj, os.environ.copy())
      self.assertEqual(2, res.returncode)
      r = json.loads(res.stdout)
      self.assertEqual("block", r.get(_DEC))
      self.assertIn("symlink", r.get("reason", "").lower())
  def test_bom_stripped_before_payload_parse_in_launch_py(self):
    """launch.py must decode stdin as UTF-8 and strip a leading BOM."""
    with _TD() as tmp:
      proj = Path(tmp)
      gl = _prep_bom(proj)
      res = _run([sys.executable, _hr(_LP), "claude"], ("\ufeff" + _PB).encode(_U8), proj, os.environ.copy(), text=False)
      self.assertEqual(0, res.returncode)
      w = _rt(gl)
      self.assertFalse(w.startswith("\ufeff"))
      self.assertEqual(_PRE, json.loads(w)[_HEN])
  def test_bom_stripped_before_payload_parse_in_launch_js(self):
    """launch.js must decode stdin as UTF-8 and strip a leading BOM."""
    node = _node(self)
    with _TD() as tmp:
      proj = Path(tmp)
      gl = _prep_bom(proj)
      res = _run([node, _hr(_LJ), "claude"], ("\ufeff" + _PB).encode(_U8), proj, os.environ.copy(), text=False)
      self.assertEqual(0, res.returncode)
      w = _rt(gl)
      self.assertFalse(w.startswith("\ufeff"))
      self.assertEqual(_PRE, json.loads(w)[_HEN])
  def test_symlinked_guard_is_refused_in_launch_js(self):
    """launch.js must deny when the guard file is a symlink."""
    node = _node(self)
    with _TD() as tmp:
      proj = _prep_symlink(Path(tmp))
      res = _run([node, _hr(_LJ), "claude"], _PB.encode(_U8), proj, os.environ.copy(), text=False)
      self.assertEqual(2, res.returncode)
      r = json.loads(res.stdout)
      self.assertEqual("block", r.get(_DEC))
      self.assertIn("symlink", r.get("reason", "").lower())
class RetrieveGateTests(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.justification = load(hooks_root(ROOT) / "retrieve_justification.py", "ce_hook_parity_retrieve")
    cls.shim = load(hooks_root(ROOT) / "receipt_shim.py", "ce_hook_parity_shim")
  def test_skill_shell_and_prompt_expansion_share_pretool_denies(self):
    j = self.justification
    with _TD() as tmp:
      proj = Path(tmp)
      (proj / "docs").mkdir()
      _wt(proj / "docs" / "a.md", "x\n")
      cmd = "cat docs/*.md"
      base = j.file_read_block_reason(project=proj, event_name=_PRE, tool_name="Bash", tool_input={_CMD: cmd}, commands=(cmd,), session_id="base")
      self.assertIsNotNone(base)
      for ev in ("PreSkillShellCommand", "UserPromptExpansion"):
        with self.subTest(event_name=ev, gate="read"):
          self.assertEqual(base, j.file_read_block_reason(project=proj, event_name=ev, tool_name="Bash", tool_input={_CMD: cmd}, commands=(cmd,), session_id=ev))
        with self.subTest(event_name=ev, gate="edit"):
          blk = j.impact_edit_block_reason(project=proj, event_name=ev, tool_name="Edit", session_id=ev, tool_input={"file_path": "kept.txt"})
          self.assertTrue(blk.startswith(j.IMPACT_EDIT_BLOCK), blk)
          self.assertIn("kept.txt", blk)
      for ev in ("PermissionRequest", "PostToolUse"):
        with self.subTest(event_name=ev, gate="read"):
          self.assertIsNone(j.file_read_block_reason(project=proj, event_name=ev, tool_name="Bash", tool_input={_CMD: cmd}, commands=(cmd,), session_id=ev))
        with self.subTest(event_name=ev, gate="edit"):
          self.assertIsNone(j.impact_edit_block_reason(project=proj, event_name=ev, tool_name="Edit", session_id=ev, tool_input={"file_path": "kept.txt"}))
  def test_shim_edit_tools_and_graph_commands_clear_owe(self):
    j = self.justification
    self.assertIn(_AGY, self.shim.SHIM_HOSTS)
    self.assertIn("apply_patch", j.EDIT_TOOLS)
    self.assertNotIn(_CUR, j.INSTRUCTION_ONLY_HOSTS)
    self.assertNotIn("opencode", j.INSTRUCTION_ONLY_HOSTS)
    with _TD() as tmp:
      proj = Path(tmp)
      with self.assertRaises(ValueError): j.record_instruction_only_impact_line(proj, _CUR)
      for cmd in ("graphify query hooks", "graphify explain hooks", "graphify affected hooks/kernel.py", "graphify path a b", "graphify god-nodes"):
        sid = "clear-" + cmd.split()[1]
        j._mark_session(proj, sid, owe=True)
        self.assertIsNotNone(j.session_retrieve_gap(proj, sid))
        j.file_read_block_reason(project=proj, event_name=_PRE, tool_name="Bash", tool_input={_CMD: cmd}, commands=(cmd,), session_id=sid)
        self.assertIsNone(j.session_retrieve_gap(proj, sid), cmd)
      echoed = "echo graphify query hooks"
      j._mark_session(proj, "keep-echo", owe=True)
      j.file_read_block_reason(project=proj, event_name=_PRE, tool_name="Bash", tool_input={_CMD: echoed}, commands=(echoed,), session_id="keep-echo")
      self.assertIsNotNone(j.session_retrieve_gap(proj, "keep-echo"), echoed)
      for cmd in ("graphify diagnose", "graphify cluster-only"):
        sid = "keep-" + cmd.split()[1]
        j._mark_session(proj, sid, owe=True)
        j.file_read_block_reason(project=proj, event_name=_PRE, tool_name="Bash", tool_input={_CMD: cmd}, commands=(cmd,), session_id=sid)
        self.assertIsNotNone(j.session_retrieve_gap(proj, sid), cmd)
  def test_branch_delta_edit_clears_and_ledger_write_is_atomic(self):
    j = self.justification
    with _TD() as tmp:
      proj = Path(tmp)
      for argv in (["git", "init"], ["git", "config", "user.email", "dev@example.com"], ["git", "config", "user.name", "Dev"]):
        subprocess.run(argv, cwd=proj, check=True, capture_output=True)
      target = proj / "kept.txt"
      _wt(target, "a\n")
      subprocess.run(["git", "add", "kept.txt"], cwd=proj, check=True)
      subprocess.run(["git", "commit", "-m", "init"], cwd=proj, check=True, capture_output=True)
      _wt(target, "b\n")
      _wt(proj / "other.txt", "c\n")
      j._mark_session(proj, "s", owe=True)
      self.assertIsNone(j.impact_edit_block_reason(project=proj, event_name=_PRE, tool_name="Edit", session_id="s", tool_input={"file_path": "kept.txt"}))
      self.assertIsNone(j.session_retrieve_gap(proj, "s"))
      self.assertIsNotNone(j.impact_edit_block_reason(project=proj, event_name=_PRE, tool_name="apply_patch", session_id="outside", tool_input={"file_path": "other.txt"}))
      called, real = {}, j.os.replace
      def spy(src, dst):
        called["yes"] = True
        return real(src, dst)
      with mock.patch.object(j.os, "replace", side_effect=spy): j._write_payload(proj, {"schemaVersion": 1, "citations": []})
      self.assertTrue(called.get("yes"))
      ledger = proj / ".chaos-engine-state" / "retrieve-justification.json"
      json.loads(_rt(ledger))
      self.assertEqual([], list(ledger.parent.glob(".retrieve-justification.*.tmp")))
  def test_prepend_macos_path_on_darwin(self):
    """launch.py must prepend /opt/homebrew/bin and ~/.local/bin on darwin."""
    launch = load(hooks_root(ROOT) / _LP, "ce_test_prepend_darwin")
    homebrew, local_bin = "/opt/homebrew/bin", str(Path("~/.local/bin").expanduser())
    with mock.patch.object(launch.sys, "platform", "darwin"), mock.patch("pathlib.Path.is_dir", return_value=True):
      env = os.environ.copy()
      orig = env.get("PATH", "")
      try:
        env["PATH"] = "/usr/bin"
        with mock.patch.dict(os.environ, env, clear=False):
          launch._prepend_macos_path_if_needed()
          new_path = os.environ.get("PATH", "")
        self.assertEqual(homebrew + os.pathsep + local_bin + os.pathsep + "/usr/bin", new_path)
      finally:
        if orig: os.environ["PATH"] = orig
        else: os.environ.pop("PATH", None)
  def test_prepend_macos_path_skipped_on_linux(self):
    """launch.py must leave PATH unchanged on linux."""
    launch = load(hooks_root(ROOT) / _LP, "ce_test_prepend_linux")
    with mock.patch.object(launch.sys, "platform", "linux"):
      orig = os.environ.get("PATH", "")
      launch._prepend_macos_path_if_needed()
      self.assertEqual(orig, os.environ.get("PATH", ""))
  def test_launch_js_prepend_macos_path_on_darwin(self):
    """launch.js must prepend /opt/homebrew/bin and ~/.local/bin on darwin."""
    node = _node(self)
    with _TD() as tmp:
      proj = Path(tmp)
      gl = _prep_path_guard(proj)
      env = os.environ.copy()
      env["CHAOS_ENGINE_PLATFORM"] = "darwin"
      env["CHAOS_ENGINE_FORCE_PATH_DIRS"] = "1"
      res = _run([node, _hr(_LJ), "claude"], _PB, proj, env)
      self.assertEqual(0, res.returncode, res.stderr)
      pv, lb = _rt(gl), require_homedir_local_bin()
      self.assertTrue(pv.startswith("/opt/homebrew/bin:" + lb + ":"), f"expected PATH to start with /opt/homebrew/bin:{lb}:, got {pv!r}")
  def test_launch_js_prepend_macos_path_skipped_on_linux(self):
    """launch.js must leave PATH unchanged on linux."""
    node = _node(self)
    with _TD() as tmp:
      proj = Path(tmp)
      gl = _prep_path_guard(proj)
      env = os.environ.copy()
      orig = env.get("PATH", "")
      env["CHAOS_ENGINE_PLATFORM"] = "linux"
      res = _run([node, _hr(_LJ), "claude"], _PB, proj, env)
      self.assertEqual(0, res.returncode, res.stderr)
      self.assertEqual(orig, _rt(gl))
  def test_darwin_path_assertion_is_not_skipped_on_this_host(self):
    """A PATH assertion must not sit inside a host is_dir() guard."""
    source = _rd_u(Path(__file__))
    checked = source.split("def test_darwin_path_assertion_is_not_skipped_on_this_host", 1)[0]
    self.assertNotIn("if Path(" + '"/opt/homebrew/bin").is_dir()', checked)
    darwin = source.split("def test_launch_js_prepend_macos_path_on_darwin", 1)[1].split("\n  def ", 1)[0]
    self.assertIn('env["CHAOS_ENGINE_PLATFORM"] = "darwin"', darwin)
    self.assertNotIn(".is_dir()", darwin)
class HookPathIssueTests(unittest.TestCase):
  """Issues 546 and 549-554. Issue 555 stays out: no Rust port and no warm worker."""
  @classmethod
  def setUpClass(cls):
    cls.launch = load(hooks_root(ROOT) / _LP, "ce_hook_path_launch")
    cls.hosts = load(runtime_root(ROOT) / "hosts.py", "ce_hook_path_hosts")
    cls.guard = load(hooks_root(ROOT) / _GP, "ce_hook_path_guard")
    cls.lifecycle = load(hooks_root(ROOT) / "lifecycle.py", "ce_hook_path_lifecycle")
    cls.install = load(ROOT / "installer" / "install.py", "ce_hook_path_install")
  def test_session_card_omits_the_token(self):
    tok = "token-fixture-value"
    text = self.lifecycle.session_start_context(tok, "activation")
    self.assertNotIn(tok, text)
    self.assertNotIn("never track it", text)
    self.assertIn("read-receipt", text)
  def test_generated_hook_commands_have_no_b64decode(self):
    u = self.hosts.grok_user_hook_command(Path("/tmp/launch.py"), windows=False)
    self.assertNotIn("b64decode", u)
    self.assertNotIn(" -c ", u)
    self.assertIn("exec python3", u)
    w = self.hosts.grok_user_hook_command(Path("/tmp/launch.py"), windows=True)
    self.assertNotIn("b64decode", w)
    self.assertNotIn(" -c ", w)
    for host in ("claude", "grok", "codex", _AGY):
      for is_win in (False, True):
        cmd = self.hosts.chaos_guard_locator_command(windows=is_win, host=host, event=_PRE)
        self.assertNotIn("b64decode", cmd)
        self.assertLessEqual(len(cmd), self.hosts.HOOK_COMMAND_MAX_CHARS)
  def test_companion_prompt_hooks_are_not_a_second_process(self):
    images = self.hosts.companion_plugin_images()
    for p in ("caveman", "ponytail"):
      key = f"plugins/{p}/.claude-plugin/plugin.json"
      self.assertEqual({}, json.loads(images[key]).get(_HK))
      self.assertEqual({}, json.loads(self.hosts.companion_plugin_payload(p)[key]).get(_HK))
  def test_safe_read_does_not_load_guard_secret_and_dotdot_do(self):
    with _TD() as tmp:
      proj = Path(tmp)
      log = proj / "guard-log"
      hd = _mk_hk(proj, f"from pathlib import Path\nPath({str(log)!r}).write_text('hit', encoding='utf-8')\nprint('{{}}')\n", install=False)
      for name in (_LP, "fast_path.py", "matchers.json"): shutil.copy(hooks_root(ROOT) / name, hd / name)
      _wt(proj / _CE / "install.py", "#\n")
      _wt(proj / "notes.txt", "hi\n")
      def run(payload: str): return _run([sys.executable, str(hd / _LP), "claude", _PRE], payload, proj)
      allowed = run(_ev(_PRE, "Read", {"file_path": "notes.txt"}))
      self.assertEqual(0, allowed.returncode, allowed.stderr)
      self.assertEqual("{}", allowed.stdout.strip())
      self.assertFalse(log.exists())
      again = run(json.dumps({"hookEventName": _PRE, "toolName": "Read", "toolInput": {"path": "notes.txt"}}))
      self.assertEqual(0, again.returncode, again.stderr)
      self.assertFalse(log.exists())
      (proj / "big.log").write_bytes(b"x" * 9000)
      large = run(_ev(_PRE, "Read", {"file_path": "big.log"}))
      self.assertEqual(0, large.returncode, large.stderr)
      self.assertTrue(log.is_file(), "a large log must reach the guard")
      for rp in ("../.env", "/etc/passwd", "missing.txt", "notes.txt"):
        tool, ti = ("Bash", {_CMD: "git status"}) if rp == "notes.txt" else ("Read", {"file_path": rp})
        dp = run(_ev(_PRE, tool, ti))
        self.assertEqual(0, dp.returncode, dp.stderr)
      self.assertTrue(log.is_file())
  def test_run_guard_does_not_execv_the_current_interpreter(self):
    with _TD() as tmp:
      root = Path(tmp)
      (root / ".chaos-engine-state").mkdir()
      _wt(root / ".chaos-engine-state" / "hook-python", sys.executable + "\n")
      guard = root / _GP
      _wt(guard, "print('{}')\n")
      with mock.patch.object(self.launch.os, "execv") as execv:
        self.launch.run_guard(root, guard, "{}")
      self.assertFalse(execv.called)
  def test_hook_time_counter_persists(self):
    with _TD() as tmp:
      root = Path(tmp)
      self.launch.record_hook_time(root, _PRE, 3.5)
      self.launch.record_hook_time(root, _PRE, 1.5)
      r = self.launch.read_hook_time(root)
      self.assertEqual(2, r["invocations"])
      self.assertEqual(5.0, r["milliseconds"])
  def test_cached_branch_skips_rev_parse(self):
    with _TD() as tmp:
      root = Path(tmp)
      (root / ".git").mkdir()
      _wt(root / ".git" / "HEAD", "ref: refs/heads/demo\n")
      state = root / ".chaos-engine-state"
      state.mkdir()
      _wt(state / "session-branch", "demo\nref: refs/heads/demo\n")
      with mock.patch.object(self.guard.subprocess, "run") as run:
        self.assertEqual("demo", self.guard._push_head_branch(root))
        self.assertFalse(run.called)
      (state / "session-branch").unlink()
      cp = subprocess.CompletedProcess(args=[], returncode=0, stdout="other\n", stderr="")
      with mock.patch.object(self.guard.subprocess, "run", return_value=cp) as run:
        self.assertEqual("other", self.guard._push_head_branch(root))
        self.assertTrue(run.called)
  def test_upgrade_copies_cached_part_loader(self):
    with _TD() as tmp:
      target = Path(tmp) / _CE
      hd = target / _HK
      hd.mkdir(parents=True)
      _wt(hd / _GP, "code = compile(part.read_text())\n")
      _wt(target / "manifest.json", '{"files": {}}\n')
      self.assertTrue(any("compiles part text" in i for i in self.install.hook_path_warnings(Path(tmp), target)))
      copied = self.install.ensure_cached_part_loader(target, ROOT)
      self.assertIn("hooks/_part_loader.py", copied)
      self.assertIn("get_code", _rd_u(hd / "_part_loader.py"))
      self.assertNotIn("compile(part.read_text())", _rd_u(hd / _GP))
      self.assertFalse(any("compiles part text" in i for i in self.install.hook_path_warnings(Path(tmp), target)))
  def test_install_precompile_writes_pyc_when_bytecode_flag_is_set(self):
    with _TD() as tmp:
      proj = Path(tmp)
      hd = _mk_hk(proj, install=False)
      _wt(hd / _LP, "print('ok')\n")
      prev, prev_pyc, prev_pf = os.environ.get("PYTHONDONTWRITEBYTECODE"), os.environ.get("PYTHONPYCACHEPREFIX"), getattr(sys, "pycache_prefix", None)
      os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
      os.environ.pop("PYTHONPYCACHEPREFIX", None)
      sys.pycache_prefix = None
      try: warning = self.install.precompile_hook_bytecode(proj)
      finally:
        sys.pycache_prefix = prev_pf
        if prev is None: os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
        else: os.environ["PYTHONDONTWRITEBYTECODE"] = prev
        if prev_pyc is not None: os.environ["PYTHONPYCACHEPREFIX"] = prev_pyc
      self.assertEqual("", warning)
      self.assertTrue(list(hd.rglob("*.pyc")))
      mf = json.loads(_rd_u(proj / ".chaos-engine-state" / "hook-bytecode.json"))
      self.assertNotEqual("read-only", mf.get("skipped"))
      self.assertIn("hooks/launch.py", mf["files"])
  def test_universal_host_identity_guard_precedence_and_project_layer_parity(self):
    cases = (
      ({"GROK_HOOK_EVENT": _PRE, "COPILOT_CLI": "1"}, "grok"),
      ({"COPILOT_CLI": "1", "CODEX_THREAD_ID": "t1"}, "copilot"),
      ({"GITHUB_COPILOT_TRACE": "1", "CODEX_THREAD_ID": "t1"}, "copilot"),
      ({"CODEX_THREAD_ID": "t1", "CURSOR_TRACE_ID": "c1"}, "codex"),
      ({"CODEX_SANDBOX": "1", "CLAUDE_CODE_ENTRYPOINT": "cli"}, "codex"),
      ({"CURSOR_TRACE_ID": "c1", "CLAUDE_CODE_ENTRYPOINT": "cli"}, _CUR),
      ({"CLAUDE_CODE_ENTRYPOINT": "cli", "OPENCODE_SESSION_ID": "o1"}, "claude"),
      ({"OPENCODE_SESSION_ID": "o1", "GEMINI_PROJECT_DIR": "/tmp/g"}, "opencode"),
      ({"OPENCODE_CLIENT": "cli", "GEMINI_PROJECT_DIR": "/tmp/g"}, "opencode"),
      ({"GEMINI_PROJECT_DIR": "/tmp/g", "CLAUDE_PROJECT_DIR": "/tmp/c"}, "gemini"),
      ({"CLAUDE_PROJECT_DIR": "/tmp/c"}, ""),
      ({"ANTIGRAVITY_AGENT": "1", "GEMINI_API_KEY": "k", "CODEX_HOME": "/tmp/x"}, ""),
    )
    for env, expected in cases: self.assertEqual(expected, self.launch._detect_invoking_host(env, {}))
    node = shutil.which("node")
    self.assertIsNotNone(node)
    with _TD() as tmp:
      proj = Path(tmp)
      hits = proj / "guard-hits.log"
      _mk_hk(proj, f"from pathlib import Path\nPath({str(hits)!r}).write_text('hit\\n', encoding='utf-8')\nprint('{{}}')\n", install=False)
      drop = {"GROK_HOOK_EVENT", "COPILOT_CLI", "CODEX_THREAD_ID", "CODEX_SANDBOX", "CURSOR_TRACE_ID", "CLAUDE_CODE_ENTRYPOINT", "OPENCODE_SESSION_ID", "OPENCODE_CLIENT", "GEMINI_PROJECT_DIR", "CLAUDE_PROJECT_DIR"}
      clean = {k: v for k, v in os.environ.items() if k not in drop and not k.startswith("GITHUB_COPILOT_")}
      payload = _ev(_PRE, "Bash", {_CMD: "echo hi"})
      for la in (["claude", _PRE], ["claude", _PRE, "--layer", "user"]):
        env = {**clean, "COPILOT_CLI": "1"}
        py_res = _run([sys.executable, _hr(_LP), *la], payload, proj, env)
        self.assertEqual(0, py_res.returncode, py_res.stderr)
        self.assertEqual("", py_res.stdout.strip())
        js_res = _run([node, _hr(_LJ), *la], payload, proj, env)
        self.assertEqual(0, js_res.returncode, js_res.stderr)
        self.assertEqual("", js_res.stdout.strip())
      ar = _run([node, _hr(_LJ), _AGY, _PRE], payload, proj, {**clean, "CODEX_THREAD_ID": "thread-1"})
      self.assertEqual(0, ar.returncode, ar.stderr)
      self.assertEqual({_DEC: "allow"}, json.loads(ar.stdout))
      self.assertFalse(self.launch._foreign_host_guard("claude", {"ANTIGRAVITY_AGENT": "1", "GEMINI_API_KEY": "x", "CODEX_HOME": "/tmp/c"}))
      self.assertFalse(hits.exists())
  def test_wave13_lazy_loads_delegation_gate_and_delete_guard(self):
    with _TD() as tmp:
      root = Path(tmp)
      (root / _CE).mkdir()
      cwd, ti, cm = {"cwd": str(root)}, {_CMD: "pytest -q"}, ("pytest -q",)
      with mock.patch.object(self.guard, "_delegation_module") as ld, mock.patch.object(self.guard, "_delete_guard") as ldg:
        self.assertEqual("", self.guard._delegation_block(cwd, _PRE, "Bash", ti, cm))
        self.assertEqual("", self.guard._delegation_commit_review(cwd, _PRE, "Bash", ti, cm))
        self.guard._finish_delegation_diff(cwd, "Bash", ti, cm)
        self.assertFalse(ld.called)
        self.assertEqual("blocked", self.guard._repair_denial("blocked", cwd))
        self.assertFalse(ldg.called)
        self.guard._repair_denial("missing tool.py", cwd)
        self.assertTrue(ldg.called)
      for tn, inp, cs in (("Edit", {"file_path": "a.py"}, ()), ("Task", {"prompt": "fix a.py"}, ()), ("Bash", {_CMD: "git commit -m x"}, ("git commit -m x",))):
        with mock.patch.object(self.guard, "_delegation_module", return_value=None) as ld:
          self.guard._delegation_block(cwd, _PRE, tn, inp, cs)
          self.assertTrue(ld.called, (tn, inp))
      state = root / ".chaos-engine-state"
      state.mkdir()
      _wt(state / "delegation-receipt.json", "{}\n")
      with mock.patch.object(self.guard, "_delegation_module", return_value=None) as ld:
        self.guard._delegation_block(cwd, _PRE, "Bash", ti, cm)
        self.assertTrue(ld.called)
      _wt(state / "diff-snapshot.json", "{}\n")
      with mock.patch.object(self.guard, "_delegation_module", return_value=None) as ld:
        self.guard._finish_delegation_diff(cwd, "Bash", ti, cm)
        self.assertTrue(ld.called)
  def test_wave2_grok_gemini_deny_exit_and_antigravity_preinvocation_dedupe(self):
    import uuid
    with _TD() as tmp:
      root = Path(tmp)
      (root / _CE).mkdir()
      with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "grok"}, clear=False):
        self.assertEqual(2, self.guard._deny({"cwd": str(root), _SID: f"s-grok-stop-{uuid.uuid4().hex}"}, "Stop", "", "keep going"))
        self.assertEqual(2, self.guard._deny({"cwd": str(root), _SID: f"s-grok-pre-{uuid.uuid4().hex}"}, _PRE, "Bash", "unsafe"))
      with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "gemini"}, clear=False):
        self.assertEqual(2, self.guard._deny({"cwd": str(root), _SID: f"s-gem-stop-{uuid.uuid4().hex}"}, "Stop", "", "keep going"))
        self.assertEqual(2, self.guard._deny({"cwd": str(root), _SID: f"s-gem-pre-{uuid.uuid4().hex}"}, _PRE, "Bash", "unsafe"))
      sid = f"agy-preinv-dedupe-{uuid.uuid4().hex}"
      with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": _AGY}, clear=False):
        fe = {_HEN: "UserPromptSubmit", "native_hook_event_name": "PreInvocation", _SID: sid, "cwd": str(root), "prompt": "build a billing system"}
        self.assertEqual(0, self.guard._prompt_entry(fe, "UserPromptSubmit", sid, _AGY))
        self.assertIsNone(self.guard._prompt_entry(fe, "UserPromptSubmit", sid, _AGY))
  def test_latency_self_check_rejects_old_loader(self):
    cp = _run([sys.executable, str(ROOT / "scripts" / "ci" / "hook_latency.py"), "--self-check"], None, None)
    self.assertEqual(0, cp.returncode, cp.stderr)
  def test_latency_floor_shift_and_p50_retry(self):
    hl = load(ROOT / "scripts" / "ci" / "hook_latency.py", "ce_hook_latency_835")
    report = {n: {"p50": 1.0, "p95": 1.0} for n in hl.LINUX_BUDGETS}
    report["pre_unmatched"] = {"p50": 45.231, "p95": 49.211}
    self.assertTrue(hl.linux_failures(report))
    self.assertEqual([], hl.linux_failures(report, floor_ms_val=13.266))
    report["pre_unmatched"] = {"p50": 68.5, "p95": 83.5}
    self.assertTrue(hl.linux_failures(report, floor_ms_val=100.0))
    self.assertIn('row["p50"] > budget["p50"] or row["p95"] > budget["p95"]', _rd_u(ROOT / "scripts" / "ci" / "hook_latency.py"))
  def test_1033_event_parent_session_id_root_lineage_and_fail_closed(self):
    fn = self.guard._event_parent_session_id
    self.assertEqual("root-1", fn({_CID: "child-1", _RCID: "root-1"}))
    self.assertEqual("root-1", fn({"conversation_id": "child-1", "root_conversation_id": "root-1"}))
    self.assertEqual("root-1", fn({_SID: "child-1", "root_conversation_id": "root-1"}))
    self.assertEqual("", fn({_CID: "root-1", _RCID: "root-1"}))
    self.assertEqual("", fn({_RCID: "root-1"}))
    self.assertEqual("", fn({_SID: "root-1", _CID: "child-1", _RCID: "root-1"}))
    self.assertEqual("", fn({_CID: "root-1", _PSID: "root-1"}))
    self.assertEqual("", fn({_CID: "child-1", _RCID: 123}))
    self.assertEqual("", fn({_PSID: "parent-1"}))
    self.assertEqual("", fn({_SID: "s1", "conversation_id": "c1", _PSID: "c1"}))
    self.assertEqual("", fn({_SID: 123, "conversation_id": "c1", _PSID: "123"}))
    self.assertEqual("", fn({_SID: "s1", "sessionId": "s2", _PSID: "p1"}))
    self.assertEqual("", fn({_CID: "child-1", _RCID: "root\n1"}))
    self.assertEqual("", fn({_CID: "child-1", _PSID: "p1", _RCID: "r1"}))
    self.assertEqual("parent-1", fn({_CID: "child-1", _PSID: "parent-1"}))
  def test_1211_hook_command_max_300_and_static_launchers(self):
    self.assertEqual(300, self.hosts.HOOK_COMMAND_MAX_CHARS)
    for win in (False, True):
      for host in ("claude", "copilot", "cursor", "codex", "gemini", "grok", "antigravity", "opencode"):
        events = (None, "Stop", "PreToolUse")
        if host == "antigravity":
          events = (*events, "PreInvocation", "PostInvocation")
        elif host == "copilot":
          events = (*events, "userPromptSubmitted")
        elif host == "cursor":
          events = (*events, "beforeShellExecution")
        for ev in events:
          cmd = self.hosts.chaos_guard_locator_command(windows=win, host=host, event=ev)
          self.assertLessEqual(len(cmd), 300, f"win={win} host={host} ev={ev} len={len(cmd)}")
          if win and host in {"grok", "antigravity"}:
            self.assertNotIn("$", cmd)
          elif host != "antigravity" or win:
            self.assertIsNone(self.hosts.powershell_hook_parse_error(cmd, cursor_pipeline=(win and host == "cursor")))
    # Assert <= 300 chars across every emitted command in every host hook document.
    surfaces = load(runtime_root(ROOT) / "hook_surfaces.py", "ce_hook_parity_surfaces_1211")
    def _walk_cmds(obj):
      if isinstance(obj, dict):
        for k in ("command", "commandWindows", "bash", "powershell"):
          v = obj.get(k)
          if isinstance(v, str):
            yield k, v
        for v in obj.values():
          yield from _walk_cmds(v)
      elif isinstance(obj, list):
        for v in obj:
          yield from _walk_cmds(v)
    for doc_name, raw_doc in (
      ("claude", json.loads(self.hosts.lifecycle_hooks_document("claude").decode("utf-8"))),
      ("codex", json.loads(self.hosts.lifecycle_hooks_document("codex").decode("utf-8"))),
      ("grok", json.loads(self.hosts.lifecycle_hooks_document("grok").decode("utf-8"))),
      ("copilot", json.loads(self.hosts.copilot_hooks_document().decode("utf-8"))),
      ("cursor", surfaces.cursor_hooks_document()),
      ("antigravity", surfaces.antigravity_hooks_document()),
    ):
      for field, cmd in _walk_cmds(raw_doc):
        self.assertLessEqual(len(cmd), 300, f"doc={doc_name} field={field} len={len(cmd)}: {cmd}")
    # Foreign hooks/run.sh must never be misclassified or deleted as ChaosEngine-owned.
    self.assertFalse(self.hosts.chaos_hook_command("sh ./scripts/hooks/run.sh"))
    merged_cur = surfaces.merge_cursor_hooks({"version": 1, "hooks": {"preToolUse": [{"command": "sh ./scripts/hooks/run.sh"}]}})
    self.assertIn({"command": "sh ./scripts/hooks/run.sh"}, merged_cur["hooks"]["preToolUse"])
    # Windows Antigravity fails CLOSED with JSON when both project and user run.py are absent,
    # AND executes user_layer current/run.py cleanly with __file__ defined (R2 P0 regression).
    user_layer = load(runtime_root(ROOT) / "user_layer.py", "ce_hook_parity_user_layer_1211")
    with _TD() as empty_tmp:
      empty_dir = Path(empty_tmp)
      user_dir = empty_dir / "ce-u"
      iso_env = {**os.environ, "HOME": str(empty_dir), "LOCALAPPDATA": str(empty_dir / "la"), "CHAOS_ENGINE_USER_DIR": str(user_dir)}
      for ev, key, expected in (("PreInvocation", "terminationBehavior", "terminate"), ("PreToolUse", "decision", "deny")):
        win_cmd = self.hosts.chaos_guard_locator_command(windows=True, host="antigravity", event=ev)
        body, tail = win_cmd[len('py -3 -c "'):].rsplit('"', 1)
        res = _run([sys.executable, "-c", body, *tail.strip().split()], "{}", empty_dir, iso_env)
        self.assertEqual(0, res.returncode, res.stderr)
        self.assertEqual(expected, json.loads(res.stdout)[key])
      # Write real user_layer forwarders (current/run.py) without user-receipt.json -> fail-closed JSON, no NameError.
      user_layer.write_current_forwarders(user_dir)
      win_cmd = self.hosts.chaos_guard_locator_command(windows=True, host="antigravity", event="PreToolUse")
      body, tail = win_cmd[len('py -3 -c "'):].rsplit('"', 1)
      res_missing = _run([sys.executable, "-c", body, *tail.strip().split()], "{}", empty_dir, iso_env)
      self.assertEqual(0, res_missing.returncode, res_missing.stderr)
      self.assertEqual("deny", json.loads(res_missing.stdout)["decision"])
      # Now populate user-receipt.json + payload hooks/run.py + launch.py -> executes through current/run.py cleanly.
      commit = "deadbeef1211"
      _wt(user_dir / "user-receipt.json", json.dumps({"commit": commit}) + "\n")
      pay_hooks = user_dir / "payload" / commit / "hooks"
      pay_hooks.mkdir(parents=True, exist_ok=True)
      shutil.copy2(hooks_root(ROOT) / "run.py", pay_hooks / "run.py")
      _wt(user_dir / "current" / _LP, "import json, sys\nprint(json.dumps({'argv': sys.argv[1:]}))\n")
      res_ok = _run([sys.executable, "-c", body, *tail.strip().split()], "{}", empty_dir, iso_env)
      self.assertEqual(0, res_ok.returncode, res_ok.stderr + res_ok.stdout)
      self.assertEqual(["antigravity", "PreToolUse", "--layer", "user"], json.loads(res_ok.stdout)["argv"])
    with _TD() as tmp:
      root = Path(tmp)
      sub = root / "src" / "pkg"
      sub.mkdir(parents=True)
      hd = root / ".chaos-engine" / "hooks"
      hd.mkdir(parents=True)
      for name in ("run.sh", "run.ps1", "run.py"):
        shutil.copy2(hooks_root(ROOT) / name, hd / name)
      _wt(hd / _LP, "import json, sys\nprint(json.dumps({'argv': sys.argv[1:]}))\n")
      res_py = _run([sys.executable, str(hd / "run.py"), "grok", "PreToolUse"], "{}", sub)
      self.assertEqual(0, res_py.returncode, res_py.stderr)
      self.assertEqual(["grok", "PreToolUse"], json.loads(res_py.stdout)["argv"])
      if os.name != "nt" and shutil.which("sh"):
        res_sh = _run([shutil.which("sh"), str(hd / "run.sh"), "claude", "PreToolUse"], "{}", sub)
        self.assertEqual(0, res_sh.returncode, res_sh.stderr)
        self.assertEqual(["claude", "PreToolUse"], json.loads(res_sh.stdout)["argv"])
        # Emitted Unix command in a fresh linked worktree finds primary run.sh via git-common-dir.
        primary = root / "primary"
        primary.mkdir()
        _wt(primary / "README.md", "hi\n")
        _run(["git", "init", "-q", "-b", "main"], None, primary)
        _run(["git", "-c", "user.name=T", "-c", "user.email=t@e", "add", "README.md"], None, primary)
        _run(["git", "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-qm", "init"], None, primary)
        phd = primary / ".chaos-engine" / "hooks"
        phd.mkdir(parents=True)
        shutil.copy2(hooks_root(ROOT) / "run.sh", phd / "run.sh")
        _wt(phd / _LP, "import json, sys\nprint(json.dumps({'argv': sys.argv[1:]}))\n")
        wt = root / "wt"
        _run(["git", "worktree", "add", "-q", str(wt)], None, primary)
        self.assertFalse((wt / ".chaos-engine").exists())
        emitted = self.hosts.chaos_guard_locator_command(windows=False, host="claude", event="PreToolUse")
        wt_res = _run([shutil.which("sh"), "-c", emitted], "{}", wt)
        self.assertEqual(0, wt_res.returncode, wt_res.stderr + wt_res.stdout)
        self.assertEqual(["claude", "PreToolUse"], json.loads(wt_res.stdout)["argv"])
if __name__ == "__main__":
  unittest.main()
