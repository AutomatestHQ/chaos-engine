from __future__ import annotations
import importlib.util, inspect, io, json, os, re, subprocess, sys, tempfile, threading, time, unittest, urllib.error, urllib.parse
import unittest.mock as mock
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
  sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
  sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry, runtime_root  # noqa: E402
def load(name: str, path: Path):
  spec = importlib.util.spec_from_file_location(name, path)
  module = importlib.util.module_from_spec(spec)
  if spec.loader is None:
    raise ImportError(f"cannot load {path}")
  spec.loader.exec_module(module)
  return module
BOOTSTRAP = load("chaos_engine_bootstrap_ux", installer_entry(ROOT, "bootstrap.py"))
INSTALL = load("chaos_engine_install_ux", installer_entry(ROOT, "install.py"))
HOSTS = load("chaos_engine_hosts_ux", runtime_root(ROOT) / "hosts.py")
_TD, _IR = tempfile.TemporaryDirectory, BOOTSTRAP.InstallReporter
_U8, _ST, _H, _RR, _CMP, _TI, _REQ = "utf-8", "status", "healthy", "recovery-required", "components", "taskImpact", "required"
_RS, _DS, _IC, _PD, _VI, _AC = "Resolve source", "Download source", "Install core", "Provision dependencies", "Verify installation", "Activate clients"
_OR, _SH, _SHC = "owner/repo", "ShaftHQ/SHAFT_ENGINE", "ShaftHQ/chaos-engine"
_SD, _TR, _FR, _AP, _HH, _ICL, _DFL = ".chaos-engine-state", ".chaos-engine-state/install-trace.json", "failure-report.txt", "agent-prompt.md", "heal-handoff.md", "install-console.log", "doctor-failure.json"
_CF, _CONT, _CP, _IFAIL, _FL = "CE-INSTALL-FAILED", "Continue ChaosEngine install in this folder.", "--copy-prompt", "Installation failed", "Fix locally with your agent"
_NO_CLR_KEYS = {"NO_COLOR", "CI", "GITHUB_ACTIONS", "CHAOS_ENGINE_JSON", "CHAOS_ENGINE_QUIET", "CHAOS_ENGINE_COLOR"}
_CLI_DROP = {"CHAOS_ENGINE_JSON", "CHAOS_ENGINE_QUIET", "CI", "NO_COLOR", "CHAOS_ENGINE_COLOR", "CHAOS_ENGINE_BRAND_SHOWN"}
_T6325_DROP = _CLI_DROP | {"CHAOS_ENGINE_ASCII", "CHAOS_ENGINE_VERBOSE", "FORCE_COLOR"}
_REM_STD = r"remaining \d{2}:\d{2}"
_ISSUE_NEW = "https://github.com/owner/repo/issues/new"
_ISSUE_99 = "https://github.com/owner/repo/issues/99"
_DOC_CMD = "python3 .chaos-engine/install.py doctor --project . --json"
_REP_CMD = "python3 .chaos-engine/install.py repair --project . --component <name>"
_TEMPLATE_YML = "chaos-engine-installer.yml"
_GH_NEW = f"{_ISSUE_NEW}?template={_TEMPLATE_YML}"
_T_A, _T_B, _T_C, _T_D, _T_E, _T_F = "a" * 40, "b" * 40, "c" * 40, "d" * 40, "e" * 40, "f" * 40
_BASE_ENV = {"TERM": "xterm", "COLUMNS": "80", "LANG": "C.UTF-8"}
def _rep(s): return _IR(stream=s)
def _repc(s, c): return _IR(stream=s, clock=c)
def _rep1(s, e): return _IR(stream=s, clock=lambda: 1.0, environ=e)
def _st_dl(r): r.start(_DS, remaining=(_IC,))
def _rd(p: Path) -> str: return p.read_text(encoding=_U8)
def _wr(p: Path, s: str) -> None: p.write_text(s, encoding=_U8)
def _ap(p: Path) -> str: return _rd(p / _SD / _AP)
def _proj(t) -> Path: return Path(t) / "project"
def _no_thread(): return mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None)
def _err(s): return mock.patch.object(BOOTSTRAP.sys, "stderr", s)
def _vt(): return mock.patch.object(_IR, "_enable_windows_vt", return_value=True)
def _env_drop(drop, **extra):
  env = {k: v for k, v in os.environ.items() if k not in drop}
  env.update(extra)
  return env
def _det(c=False, x=False, g=False, m=False, p=False):
  return [("claude", "Claude Code", c), ("codex", "Codex", x), ("grok", "Grok", g), ("gemini", "Gemini", m), ("copilot", "GitHub Copilot", p)]
def _issue_url(p: Path) -> str:
  return next(l.split("Issue: ", 1)[1] for l in _rd(p / _SD / _FR).splitlines() if l.startswith("Issue: "))
def _qs(url: str): return urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
def _doc_ok(commit=_T_A, comps=None, clients=None):
  return {"schemaVersion": 2, "identity": INSTALL.CANONICAL_IDENTITY, "kind": "doctor", _ST: _H, "commit": commit, "distribution": "portable", "policySha256": "0" * 64, "kernel": {_ST: _H}, "hosts": {_ST: _H}, "dependencies": {_ST: _H}, _CMP: comps if comps is not None else {"core": {_ST: _H, _TI: _REQ}}, "clients": clients if clients is not None else {}}
def _mk_state(p: Path, trace: str | None = '{"status":"failed"}\n') -> Path:
  st = p / _SD
  st.mkdir(parents=True, exist_ok=True)
  if trace is not None: _wr(st / "install-trace.json", trace)
  return st
def _run_boot(argv, *, stdout=None, stderr=None, env=None, clear=False, **kw):
  st_out = stdout if stdout is not None else io.StringIO()
  st_err = stderr if stderr is not None else io.StringIO()
  e_ctx = mock.patch.dict(os.environ, env, clear=clear) if env is not None else mock.patch.dict(os.environ, {}, clear=False)
  with mock.patch.object(BOOTSTRAP, "install_latest", **kw), mock.patch.object(BOOTSTRAP.sys, "stdout", st_out), mock.patch.object(BOOTSTRAP.sys, "stderr", st_err), mock.patch.object(BOOTSTRAP.sys, "argv", argv), e_ctx:
    return BOOTSTRAP.main(), st_out, st_err
def _run_doc(proj, doc, argv, stdout, stderr=None):
  ctxs = [mock.patch.dict(os.environ, {"XDG_DATA_HOME": proj, "CHAOS_ENGINE_USER_DIR": proj}), mock.patch.object(INSTALL, "status_json", return_value=doc), mock.patch.object(INSTALL.sys, "stdout", stdout), mock.patch.object(INSTALL.sys, "argv", argv)]
  if stderr is not None: ctxs.append(mock.patch.object(INSTALL.sys, "stderr", stderr))
  with ctxs[0], ctxs[1], ctxs[2], ctxs[3]:
    if stderr is not None:
      with ctxs[4]: return INSTALL.main()
    return INSTALL.main()
class _Tty(io.StringIO):
  encoding = _U8
  def isatty(self): return True
class _Clock:
  def __init__(self): self.now = 0.0
  def __call__(self): return self.now
class Response(io.BytesIO):
  def __enter__(self): return self
  def __exit__(self, *_args): self.close()
class InstallerUxTests(unittest.TestCase):
  def test_reporter_brand_is_first_and_pipe_output_is_durable(self):
    stream = io.StringIO()
    clock = iter((10.0, 12.0, 12.0, 15.0)).__next__
    with mock.patch.dict(os.environ, _BASE_ENV, clear=True):
      r = _IR(stream=stream, clock=clock, environ=_BASE_ENV)
      r.start(_RS, remaining=(_DS,))
      r.complete(_RS, remaining=(_DS,))
    out = stream.getvalue()
    self.assertNotIn("transparent automation", out)
    self.assertNotIn("AUTONOMOUS INSTALL", out)
    self.assertIn("ChaosEngine", out)
    self.assertNotIn("QUANTUM MANDATE", out)
    self.assertGreaterEqual(out.split("DONE", 1)[0].count("\n"), 3)
    self.assertNotIn("START ", out)
    self.assertIn(f"DONE  {_RS}", out)
    self.assertNotIn("\r", out)
    self.assertNotIn("\x1b", out)
  def test_reporter_uses_fixed_height_checklist_for_tty(self):
    stream = _Tty()
    env = _env_drop(_NO_CLR_KEYS, TERM="xterm", COLORTERM="truecolor")
    with mock.patch.dict(os.environ, env, clear=True), _vt():
      r = _rep1(stream, env)
      try:
        r.start(_DS, remaining=(_IC,), detail="https://example.invalid/source")
        out = stream.getvalue()
        self.assertNotIn("transparent automation", out)
        self.assertNotIn("AUTONOMOUS INSTALL", out)
        self.assertIn("ChaosEngine", out)
        self.assertIn("\x1b[38;2;255;59;77m", out)
        running = next(l for l in out.splitlines() if "running" in l)
        self.assertNotIn("38;2;", running)
        self.assertIn("\x1b[36m", running)
        self.assertNotIn("\x1b[34m", out)
        self.assertIn("[", out)
        self.assertIn(_DS, out)
        self.assertIn("running", out)
        self.assertIn(_IC, out)
        self.assertIn("Elapsed 00:00", out)
        self.assertNotIn("Trace (last", out)
        self.assertNotIn("\n  Status\n", out)
        self.assertIn("└─", out)
        self.assertRegex(out, r"0/2")
        self.assertNotIn("ETA calculating", out)
        self.assertNotIn("Current action:", out)
        self.assertIn("\x1b[", out)
      finally: r.close()
    self.assertFalse(any(t.name == "chaos-engine-installer" for t in threading.enumerate()))
  def test_live_and_pipe_announce_use_aligned_project_source(self):
    pipe = io.StringIO()
    with mock.patch.dict(os.environ, _BASE_ENV, clear=True):
      _IR(stream=pipe, clock=lambda: 1.0, environ=_BASE_ENV).announce(Path("/project"), _SH, "main")
    po = pipe.getvalue()
    self.assertIn("Project", po)
    self.assertIn("Source", po)
    self.assertIn(f"{_SH}@main", po)
    self.assertNotIn("Install root:", po)
    self.assertNotIn("\x1b", po)
    dumb = io.StringIO()
    denv = {**_BASE_ENV, "TERM": "dumb"}
    with mock.patch.dict(os.environ, denv, clear=True):
      _IR(stream=dumb, clock=lambda: 1.0, environ=denv).announce(Path("/project"), _SH, "main")
    self.assertEqual(f"[ChaosEngine {BOOTSTRAP.product_version()}] {_SH}@main\n", dumb.getvalue())
    stream = _Tty()
    env = _env_drop({"NO_COLOR"}, TERM="xterm")
    with mock.patch.dict(os.environ, env, clear=True), _vt(), _no_thread():
      tty = _IR(stream=stream, clock=lambda: 1.0)
      tty.announce(Path("/project"), _OR, "main")
      tty.start(_DS)
      tty.close()
    live = stream.getvalue()
    self.assertIn("Project", live)
    self.assertNotIn("Trace (last", live)
    self.assertNotIn("Install root:", live)
  def test_narrow_tty_announce_keeps_ansi_reset_on_project_source(self):
    stream = _Tty()
    env = _env_drop(_NO_CLR_KEYS | {"FORCE_COLOR", "COLORTERM"}, TERM="xterm", COLUMNS="100")
    with mock.patch.dict(os.environ, env, clear=True), _vt(), _no_thread():
      r = _rep1(stream, env)
      r.announce(Path("/very/long/project/path"), "owner/very-long-repo", "main")
      r.close()
    live = stream.getvalue()
    self.assertIn("Project", live)
    self.assertIn("\x1b[2m", live)
    self.assertIn("\x1b[0m", live)
    self.assertNotIn("38;2;", live)
    self.assertNotIn("\x1b[34m", live)
    self.assertFalse(live.rstrip().endswith("\x1b[2m"))
    codes = re.findall(r"\x1b\[([0-9;]*)m", live)
    self.assertEqual(codes.count("0"), len(codes) - codes.count("0"))
    pipe = io.StringIO()
    _IR(stream=pipe, clock=lambda: 1.0).announce(Path("/project"), _SH, "main")
    self.assertNotIn("\x1b", pipe.getvalue())
  def test_ticker_updates_elapsed_each_second_during_blocking_work(self):
    stream = _Tty()
    env = _env_drop({"CI", "GITHUB_ACTIONS", "CHAOS_ENGINE_JSON", "CHAOS_ENGINE_QUIET"}, TERM="xterm", NO_COLOR="1")
    with mock.patch.dict(os.environ, env, clear=True):
      r = _IR(stream=stream, environ=env)
      try:
        r.start(_VI)
        deadline = time.monotonic() + 6
        while len(set(re.findall(r"Elapsed 00:0[1-9]", stream.getvalue()))) < 2 and time.monotonic() < deadline:
          time.sleep(0.05)
      finally: r.close()
    out = stream.getvalue()
    ticks = []
    for m in re.findall(r"Elapsed 00:(\d\d)", out):
      v = int(m)
      if not ticks or ticks[-1] != v: ticks.append(v)
    nz = [t for t in ticks if t >= 1]
    self.assertGreaterEqual(len(nz), 2, out)
    self.assertEqual(nz, sorted(nz), out)
  def test_tty_reporter_honors_plain_and_ascii_fallbacks_and_width(self):
    class NarrowAsciiTty(_Tty): encoding = "ascii"
    stream = NarrowAsciiTty()
    with mock.patch.dict(os.environ, {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "38"}):
      r = _IR(stream=stream, clock=lambda: 1.0)
      try: r.start(_DS, detail="https://example.invalid/a/very/long/source")
      finally: r.close()
    out = stream.getvalue()
    self.assertNotIn("\x1b", out)
    self.assertNotIn("✓", out)
    self.assertNotIn("transparent automation", out)
    self.assertNotIn("AUTONOMOUS INSTALL", out)
    self.assertIn("ChaosEngine", out)
    self.assertNotIn("https:\n//", out)
    for line in out.splitlines():
      if BOOTSTRAP.line_may_exceed_width(line): continue
      self.assertLessEqual(len(line), 38, line)
  def test_narrow_width_is_one_identity_line(self):
    lines = BOOTSTRAP.brand_lines(width=27, color=False, unicode=False)
    self.assertEqual(1, len(lines))
    self.assertTrue(lines[0].startswith("[ChaosEngine"))
    self.assertLessEqual(len(lines[0]), 27)
    self.assertNotIn("C|*|E", lines[0])
    full = f"[ChaosEngine {BOOTSTRAP.product_version()}]"
    self.assertEqual(full, lines[0])
    self.assertEqual(len(full), len(lines[0]))
    edge = len(full)
    self.assertNotEqual(BOOTSTRAP.brand_lines(width=edge - 1, color=False, unicode=False), BOOTSTRAP.brand_lines(width=edge, color=False, unicode=False))
    stream = _Tty()
    env = _env_drop({"CHAOS_ENGINE_BRAND_SHOWN", "NO_COLOR"}, TERM="xterm", COLUMNS="20", NO_COLOR="1")
    with mock.patch.dict(os.environ, env, clear=True), _no_thread():
      r = _rep1(stream, env)
      r.start(_RS, remaining=())
      r.close()
    out = stream.getvalue()
    self.assertIn("[ChaosEngine", out)
    self.assertNotIn("C|*|E", out)
    self.assertNotIn("Ǝ", out)
    self.assertIn("ChaosEngine", out)
  def test_wide_brands_follow_the_svg_mark_and_keep_a_red_core(self):
    sha = "0123456789abcdef0123456789abcdef01234567"
    wide = BOOTSTRAP.brand_lines(width=80, color=False, unicode=True)
    stacked = BOOTSTRAP.brand_lines(width=50, color=False, unicode=True)
    narrow = BOOTSTRAP.brand_lines(width=30, color=False, unicode=True, repository=_SHC, ref="main", sha=sha)
    for i, (g, _m) in enumerate(BOOTSTRAP.BRAND_MARK_WIDE): self.assertTrue(wide[i].startswith("  " + g), wide[i])
    for i, (g, _m) in enumerate(BOOTSTRAP.BRAND_MARK_STACK): self.assertEqual(g, stacked[i])
    self.assertEqual(1, len(narrow))
    self.assertTrue(narrow[0].startswith("[ChaosEngine "))
    self.assertLessEqual(len(narrow[0]), 30)
    self.assertTrue(narrow[0].endswith("…"))
    full = BOOTSTRAP.brand_lines(width=120, color=False, unicode=False, repository=_SHC, ref="main", sha=sha)
    self.assertEqual(1, len(full))
    self.assertIn(f"{_SHC}@main", full[0])
    self.assertIn("(0123456789ab)", full[0])
    self.assertNotIn("…", full[0])
    colored = "\n".join(BOOTSTRAP.brand_lines(width=120, color=True, unicode=True, truecolor=True))
    ansi256 = "\n".join(BOOTSTRAP.brand_lines(width=120, color=True, unicode=True, color_level="256"))
    ansi = "\n".join(BOOTSTRAP.brand_lines(width=120, color=True, unicode=True))
    plain = "\n".join(wide)
    self.assertIn("ChaosEngine", plain)
    self.assertIn(BOOTSTRAP.CYBERNETIC_RED, colored)
    self.assertIn(BOOTSTRAP.ANSI_256_RED, ansi256)
    self.assertNotIn("38;2;", ansi)
    self.assertIn(BOOTSTRAP.ANSI_RED, ansi)
    self.assertNotIn("\x1b[34m", colored)
    self.assertNotIn("\x1b[36m", colored)
    self.assertNotIn("\x1b", plain)
    beside = BOOTSTRAP.brand_lines(width=120, color=False, unicode=True, header=["Project demo", "Source origin"])
    gap = " " * BOOTSTRAP.mark_clear_space(BOOTSTRAP.BRAND_MARK_WIDE)
    self.assertIn(gap + "Project demo", beside[4])
    self.assertEqual(BOOTSTRAP.mark_clear_space(BOOTSTRAP.BRAND_MARK_WIDE), gap.count(" "))
  def test_wide_header_omits_chaos_engine_wordmark(self):
    """The version sits vertically centered beside the 9x15 mark. The frame does not print CHAOS ENGINE."""
    version = BOOTSTRAP.product_version()
    scans = [g.rstrip() for g, _m in BOOTSTRAP.BRAND_WORDMARK_WIDE]
    self.assertTrue(scans and all(scans))
    self.assertIn(BOOTSTRAP.BRAND_WORDMARK_WIDE[0][0][:1], {"█", "▛"})
    for w in (32, 60, 64, 80, 120, 200):
      blob = "\n".join(BOOTSTRAP.brand_lines(width=w, color=False, unicode=True))
      self.assertNotIn("CHAOS ENGINE", blob)
      self.assertIn(version, blob)
    wide = BOOTSTRAP.brand_lines(width=80, color=False, unicode=True, header=["Project demo", "Source origin"])
    self.assertIn("ChaosEngine " + version, wide[3])
    self.assertIn("Project demo", wide[4])
    self.assertNotEqual("", wide[3].strip())
    self.assertNotEqual("", wide[4].strip())
    for w in (32, 63):
      stacked = BOOTSTRAP.brand_lines(width=w, color=False, unicode=True)
      self.assertNotIn("CHAOS ENGINE", "\n".join(stacked))
      self.assertTrue(any(version in l for l in stacked), stacked)
      for g, _m in BOOTSTRAP.BRAND_MARK_STACK: self.assertIn(g, stacked)
    narrow = BOOTSTRAP.brand_lines(width=31, color=False, unicode=True)
    self.assertEqual(1, len(narrow))
    self.assertIn("[ChaosEngine", narrow[0])
    self.assertNotIn("CHAOS ENGINE", narrow[0])
    ascii_w = BOOTSTRAP.brand_lines(width=120, color=False, unicode=False)
    self.assertEqual(1, len(ascii_w))
    self.assertIn("[ChaosEngine", ascii_w[0])
    self.assertNotIn("CHAOS ENGINE", ascii_w[0])
  def test_embedded_version_mirrors_version_and_checkout_derives_head(self):
    pin = _rd(ROOT / "VERSION").strip()
    self.assertIn(f'_EMBEDDED_VERSION = "{pin}"', _rd(installer_entry(ROOT, "bootstrap.py")))
    version = BOOTSTRAP._local_git_version(ROOT) or pin
    self.assertEqual(version, BOOTSTRAP.product_version())
    with mock.patch.object(BOOTSTRAP.Path, "read_text", side_effect=OSError):
      self.assertEqual(BOOTSTRAP._local_git_version(ROOT) or BOOTSTRAP._EMBEDDED_VERSION, BOOTSTRAP.product_version())
    self.assertIn(version, BOOTSTRAP.identity_line(version=version))
    self.assertIn(version, "\n".join(BOOTSTRAP.brand_lines(width=120, color=False, unicode=True)))
  def test_download_progress_uses_measured_bytes_and_rolling_rate(self):
    clock, stream = _Clock(), _Tty()
    with mock.patch.dict(os.environ, {"TERM": "xterm"}), _no_thread():
      r = _repc(stream, clock)
      try:
        _st_dl(r)
        r.begin_download(1000, detail="source files")
        self.assertNotIn("calculating", stream.getvalue())
        clock.now = 1.0; r.downloaded(250)
        clock.now = 2.0; r.downloaded(250)
        r._render_locked()
        out = stream.getvalue()
        self.assertIn("250 B/s", out)
        self.assertIn("Elapsed", out)
        self.assertNotRegex(out, _REM_STD)
        self.assertNotIn("ETA calculating", out)
        self.assertNotIn("Current action:", out)
      finally: r._stop.set(); r._thread = None
  def test_download_keeps_pending_stages_and_completed_durations_without_remaining_time(self):
    clock, stream = _Clock(), _Tty()
    with mock.patch.dict(os.environ, {"TERM": "xterm", "NO_COLOR": "1"}), _no_thread():
      r = _repc(stream, clock)
      try:
        r.start(_RS, remaining=(_DS, _IC, _VI))
        clock.now = 4.0; r.complete(_RS, remaining=(_DS, _IC, _VI))
        r.start(_DS, remaining=(_IC, _VI))
        r.begin_download(1000)
        clock.now = 5.0; r.downloaded(250)
        clock.now = 6.0; r.downloaded(250)
        r._render_locked()
        out = stream.getvalue()
        self.assertRegex(out, r"Resolve source +00:04")
        self.assertIn(_IC, out)
        self.assertIn(_VI, out)
        self.assertIn("250 B/s", out)
        self.assertIn("Elapsed", out)
        self.assertNotRegex(out, _REM_STD)
        self.assertNotIn("ETA calculating", out)
      finally: r._stop.set(); r._thread = None
  def test_stalled_transfer_waits_without_stale_speed_or_remaining_time(self):
    clock, stream = _Clock(), _Tty()
    with mock.patch.dict(os.environ, {"TERM": "xterm"}), _no_thread():
      r = _repc(stream, clock)
      try:
        _st_dl(r)
        r.begin_download(1000)
        clock.now = 1.0; r.downloaded(250)
        clock.now = 2.0; r.downloaded(250)
        stream.seek(0); stream.truncate(0)
        clock.now = 11.0; r._render_locked()
        out = stream.getvalue()
        self.assertIn("waiting for data", out)
        self.assertIn("Elapsed", out)
        self.assertNotRegex(out, _REM_STD)
        self.assertNotIn("250 B/s", out)
      finally: r._stop.set(); r._thread = None
  def test_progress_never_renders_remaining_time_as_bytes_advance(self):
    clock, stream = _Clock(), _Tty()
    with mock.patch.dict(os.environ, {"TERM": "xterm"}), _no_thread():
      r = _repc(stream, clock)
      try:
        r.start(_RS, remaining=(_DS, _IC))
        clock.now = 4.0; r.complete(_RS, remaining=(_DS, _IC))
        _st_dl(r); r.begin_download(1000)
        clock.now = 5.0; r.downloaded(500); first = stream.getvalue()
        clock.now = 7.0; r.downloaded(1); second = stream.getvalue()
        for out in (first, second):
          self.assertNotRegex(out, _REM_STD)
          self.assertNotIn("ETA calculating", out)
      finally: r._stop.set(); r._thread = None
  def test_redirected_stalled_transfer_emits_waiting_heartbeat(self):
    clock, stream = _Clock(), io.StringIO()
    with _no_thread():
      r = _repc(stream, clock)
      r.start(_DS)
      r.begin_download(1000)
    self.assertIsNotNone(r._thread)
    r._stop.set(); r._thread = None
    clock.now = 1.0; r.downloaded(250)
    clock.now = 2.0; r.downloaded(250)
    r._render_locked()
    self.assertRegex(stream.getvalue(), r"250 B/s|Elapsed")
    stream.seek(0); stream.truncate(0)
    clock.now = 11.0; r._stop = mock.Mock(); r._stop.wait.side_effect = (False, True)
    r._ticker()
    out = stream.getvalue()
    self.assertIn("waiting for data", out)
    self.assertNotRegex(out, _REM_STD)
    self.assertNotIn("B/s", out)
  def test_success_cta_reports_agent_session_and_user_guide_on_stderr(self):
    stream = io.StringIO()
    r = _rep(stream)
    r.start(_AC); r.complete(_AC)
    r.success(Path("/project"), {"commit": _T_A, _ST: _H, _CMP: {"memory": {_ST: _H}, "core": {_ST: _H}}}, {"codex": {_ST: _H}, "claude": {_ST: _H}}, repository=_SH)
    out = stream.getvalue()
    self.assertLess(out.index(f"DONE  {_AC}"), out.index("Installed in"))
    self.assertIn("Installed in", out)
    self.assertNotIn("Installation Successful!", out)
    self.assertNotIn("You can now start a new agent session using Codex, Claude, Grok, Gemini, or Copilot", out)
    self.assertIn(f"Resolved commit: {_T_A}", out)
    self.assertIn("Doctor: healthy (2/2 components healthy)", out)
    self.assertIn("Clients: claude, codex", out)
    self.assertIn("https://docs.automatest.org/chaos/", out)
    self.assertIn(f"Full install trace: {Path('/project/' + _TR).as_posix()}", out)
    self.assertNotIn("Owned managed dependencies", out)
    self.assertNotIn("Continue working in", out)
    self.assertNotIn("To get started:", out)
    self.assertNotIn("First-session brief:", out)
    self.assertNotIn("Landed: portable core", out)
    self.assertNotIn("Caveman", out)
    self.assertIn("invoke /chaos-engine", out)
    self.assertIn("doctor --project . anytime", out)
    self.assertNotIn("uninstall", out.casefold())
    self.assertNotIn("\x1b[", out)
    self.assertNotIn("\r", out)
    self.assertLessEqual(len(out[out.index("Installed in"):].splitlines()), 18)
  def test_success_counts_compatible_legacy_in_healthy_total(self):
    stream = io.StringIO()
    _rep(stream).success(Path("/project"), {"commit": _T_A, _ST: _H, _CMP: {"memory": {_ST: "compatible-legacy"}, "core": {_ST: _H}}}, {"codex": {_ST: _H}}, repository=_SH)
    self.assertIn("Doctor: healthy (2/2 components healthy)", stream.getvalue())
  def test_trace_persists_every_event_beyond_live_tty_limit(self):
    r = _rep(io.StringIO())
    with _TD() as tmp:
      proj = Path(tmp)
      for i in range(BOOTSTRAP.TRACE_LIMIT + 1): r.trace(f"event {i}")
      BOOTSTRAP.write_install_trace(proj, {_ST: "installed"}, r.traces)
      trace = json.loads(_rd(proj / _TR))
    self.assertEqual(BOOTSTRAP.TRACE_LIMIT + 1, len(trace["trace"]))
    self.assertEqual("event 0", trace["trace"][0][1])
    self.assertEqual(f"event {BOOTSTRAP.TRACE_LIMIT}", trace["trace"][-1][1])
  def test_tty_success_stops_ticker_before_writing_cta(self):
    stream = _Tty()
    with mock.patch.dict(os.environ, {"TERM": "xterm", "NO_COLOR": "1"}), _no_thread():
      r = _rep(stream)
      r.start(_AC)
      r.success(Path("/project"), {}, {}, repository=_OR)
    self.assertTrue(r._stop.is_set())
    self.assertIn("Installed in", stream.getvalue())
  def test_tty_success_uses_brand_colors_without_painting_every_line(self):
    stream = _Tty()
    env = _env_drop(_NO_CLR_KEYS | {"COLORTERM"}, TERM="xterm")
    with mock.patch.dict(os.environ, env, clear=True), _vt(), _no_thread():
      _IR(stream=stream, environ=env).success(Path("/project"), {"commit": _T_B, _ST: _H, _CMP: {}}, {"claude": {_ST: _H}}, repository=_SH)
    out = stream.getvalue()
    self.assertIn("\x1b[32mInstalled in 00:00 · Doctor healthy\x1b[0m", out)
    self.assertIn("\x1b[2mNext\x1b[0m", out)
    self.assertNotIn("To get started:", out)
    self.assertNotIn("Resolved commit:", out)
    self.assertNotIn("38;2;", out)
    self.assertNotIn("\x1b[34m", out)
    self.assertNotIn("\r", out)
  def test_core_and_provision_are_sequential_not_both_running(self):
    """#5635: Install core and Provision dependencies must not both show running."""
    stream, clock = _Tty(), _Clock()
    with mock.patch.dict(os.environ, {"TERM": "xterm", "NO_COLOR": "1"}), _no_thread():
      r = _repc(stream, clock)
      try:
        r.start(_RS, remaining=(_IC, _PD, _VI))
        clock.now = 4.0; r.complete(_RS, remaining=(_IC, _PD, _VI))
        r.start(_IC, remaining=(_PD, _VI)); r._render_locked()
        mid = stream.getvalue()
        self.assertIn(_IC, mid)
        rl = [l for l in mid.splitlines() if " running" in l]
        self.assertTrue(any(_IC in l for l in rl))
        self.assertFalse(any(_PD in l for l in rl), rl)
        r.complete(_IC, remaining=(_PD, _VI))
        r.start(_PD, remaining=(_VI,))
        r.trace("download https://example.test/tool.tgz")
        r.trace("run uv python install 3.12 --no-progress")
        stream.truncate(0); stream.seek(0); clock.now = 5.0; r._render_locked()
        out = stream.getvalue()
        rl = [l for l in out.splitlines() if " running" in l]
        self.assertTrue(any(_PD in l for l in rl))
        self.assertFalse(any(_IC in l for l in rl), rl)
        self.assertIn(_VI, r.remaining_operations)
        traced = "\n".join(m for _e, m in r.traces)
        self.assertIn("download https://example.test/tool.tgz", traced)
        self.assertIn("run uv python install 3.12 --no-progress", traced)
        self.assertNotIn("download https://example.test/tool.tgz", out)
        self.assertNotIn("run uv python install 3.12 --no-progress", out)
        self.assertRegex(out, r"Resolve source +00:04")
        self.assertNotRegex(out, _REM_STD)
      finally: r._stop.set(); r._thread = None
  def test_safe_command_trace_redacts_secret_looking_values(self):
    line = BOOTSTRAP.safe_command_trace(["tool", "--token=abcd", "deadbeefdeadbeefdeadbeefdeadbeef", "ok"])
    self.assertIn("ok", line)
    self.assertNotIn("abcd", line)
    self.assertNotIn("deadbeefdeadbeefdeadbeefdeadbeef", line)
    self.assertIn("***", line)
  def test_reporter_transition_helper_makes_core_and_provision_exclusive(self):
    r = _IR(stream=io.StringIO(), clock=lambda: 1.0)
    r.start(_IC, remaining=(_PD, _VI))
    INSTALL._reporter_transition_to_provision(r, detail="uv/python/node")
    self.assertNotIn(_IC, getattr(r, "_in_flight", ()))
    self.assertIn(_IC, r.completed_operations)
    self.assertEqual(_PD, r.current_operation)
    self.assertIn(_PD, r._in_flight)
    self.assertEqual(1, len([x for x in r._in_flight if x == _PD]))
  def test_non_tty_history_has_timestamp_result_duration_and_current_action(self):
    clock, stream = _Clock(), io.StringIO()
    r = _repc(stream, clock)
    r.start(_RS, remaining=(_DS,), detail="main")
    clock.now = 2.25; r.complete(_RS, remaining=(_DS,))
    out = stream.getvalue()
    self.assertNotIn("Current action:", out)
    self.assertNotIn("START ", out)
    self.assertIn(f"[1/2] DONE  {_RS}", out)
    self.assertNotIn(f"PASS {_RS}", out)
    self.assertEqual(("PASS", _RS), r.history[-1][1:3])
  def test_interactive_confirmation_accepts_only_y_or_yes(self):
    for ans in ("y\n", "YES\n"): BOOTSTRAP.confirm_operation(_DS, input_stream=io.StringIO(ans), output=io.StringIO())
    for ans in ("\n", "ok\n", "n\n"):
      with self.assertRaisesRegex(BOOTSTRAP.InstallCancelled, f"cancelled before {_DS}"):
        BOOTSTRAP.confirm_operation(_DS, input_stream=io.StringIO(ans), output=io.StringIO())
  def test_interactive_terminal_preflight_happens_before_network(self):
    called = False
    def opener(*_a, **_k):
      nonlocal called; called = True
      raise AssertionError("network must not run")
    with _TD() as tmp:
      with self.assertRaisesRegex(RuntimeError, "interactive mode requires"):
        BOOTSTRAP.install_latest(Path(tmp), repository=_OR, interactive=True, terminal_factory=lambda: (_ for _ in ()).throw(OSError("no tty")), opener=opener)
    self.assertFalse(called)
  def test_default_api_never_requests_confirmation(self):
    self.assertFalse(inspect.signature(BOOTSTRAP.install_latest).parameters["interactive"].default)
  @staticmethod
  def _clean_cli_env(): return _env_drop(_CLI_DROP)
  def test_cli_keeps_json_on_stdout_and_ux_on_stderr(self):
    res = {_ST: "installed", "root": "/project", "commit": _T_A}
    code, out, err = _run_boot(["bootstrap.py", "--project", ".", "--repository", _OR], env=self._clean_cli_env(), clear=True, return_value=res)
    self.assertEqual(0, code)
    self.assertEqual(res, json.loads(out.getvalue()))
    self.assertNotIn("transparent automation", err.getvalue())
    self.assertNotIn("AUTONOMOUS INSTALL", err.getvalue())
    self.assertNotIn("{", err.getvalue())
  def test_cli_tty_writes_full_result_and_trace_without_stdout_json(self):
    res = {_ST: "installed", "root": "/project", "commit": _T_A, "doctor": {_H: True}}
    with _TD() as tmp:
      proj = Path(tmp)
      code, out, _err_s = _run_boot(["bootstrap.py", "--project", str(proj), "--repository", _OR], stdout=_Tty(), env=self._clean_cli_env(), clear=True, return_value=res)
      self.assertEqual(0, code)
      trace = json.loads(_rd(proj / _TR))
    self.assertEqual(res, trace["result"])
    self.assertEqual([], trace["trace"])
    self.assertNotIn('"doctor"', out.getvalue())
  def test_cli_failure_writes_trace(self):
    with _TD() as tmp:
      proj = Path(tmp)
      code, _o, _e = _run_boot(["bootstrap.py", "--project", str(proj), "--repository", _OR, "--scope", "project", "--allow-non-project"], env=self._clean_cli_env(), clear=True, side_effect=RuntimeError("install failed"))
      self.assertEqual(1, code)
      trace = json.loads(_rd(proj / _TR))
    self.assertEqual("failed", trace["result"][_ST])
    with _TD() as tmp:
      proj2 = Path(tmp) / "proj"; proj2.mkdir()
      st_dir = Path(tmp) / "ustate"
      env2 = {**self._clean_cli_env(), "CHAOS_ENGINE_STATE_DIR": str(st_dir)}
      code2, _o2, _e2 = _run_boot(["bootstrap.py", "--project", str(proj2), "--repository", _OR], env=env2, clear=True, side_effect=RuntimeError("boom"))
      self.assertEqual(1, code2)
      self.assertFalse((proj2 / _SD).exists())
      self.assertTrue((st_dir / "install-trace.json").is_file())
  def test_cli_tty_ignores_inherited_chaos_engine_json_env(self):
    res = {_ST: "installed", "root": "/project", "commit": _T_A, "doctor": {_H: True}}
    with _TD() as tmp:
      proj = Path(tmp)
      code, out, _e = _run_boot(["bootstrap.py", "--project", str(proj), "--repository", _OR], stdout=_Tty(), env={"CHAOS_ENGINE_JSON": "1"}, return_value=res)
      self.assertEqual(0, code)
      first_out = out.getvalue()
    self.assertIn('"doctor"', first_out)
    with _TD() as tmp:
      proj = Path(tmp)
      code2, out2, _e2 = _run_boot(["bootstrap.py", "--project", str(proj), "--repository", _OR], stdout=_Tty(), env=_env_drop(_CLI_DROP), clear=True, return_value=res)
      self.assertEqual(0, code2)
    self.assertNotIn('"doctor"', out2.getvalue())
  def test_detect_install_hosts_marks_path_clis(self):
    mapping = {"claude": "/bin/claude", "codex": "/bin/codex"}
    by_id = {hid: found for hid, _lbl, found in BOOTSTRAP.detect_install_hosts(which=mapping.get)}
    self.assertTrue(by_id["claude"])
    self.assertTrue(by_id["codex"])
    self.assertFalse(by_id["grok"])
    self.assertFalse(by_id["gemini"])
    self.assertFalse(by_id["copilot"])
  def test_first_run_wizard_explains_hosts_companions_and_next_actions(self):
    stream = io.StringIO()
    BOOTSTRAP.run_first_run_wizard(project=Path("/project"), repository=_OR, with_maven_tools=True, input_stream=io.StringIO("y\ny\n"), output=stream, which=lambda n: "/bin/claude" if n == "claude" else None)
    out = stream.getvalue()
    self.assertIn("ChaosEngine first-run wizard", out)
    self.assertIn("Detected host CLIs: Claude Code", out)
    self.assertIn("Caveman + Ponytail", out)
    self.assertIn("Maven Tools MCP", out)
    self.assertIn("Hosts", out)
    self.assertIn("on PATH", out)
    self.assertIn("not on PATH", out)
    self.assertIn("Claude Code:", out)
    self.assertIn("Codex:", out)
    self.assertIn("Grok:", out)
    self.assertIn("Gemini:", out)
    self.assertIn("GitHub Copilot:", out)
  def test_first_run_wizard_cancel_before_network_leaves_path_unchanged(self):
    called = False
    def opener(*_a, **_k):
      nonlocal called; called = True
      raise AssertionError("network must not run")
    class Terminal:
      def __enter__(self): return io.StringIO("\nn\n")
      def __exit__(self, *_e): return False
    with _TD() as tmp:
      with self.assertRaises(BOOTSTRAP.InstallCancelled):
        BOOTSTRAP.install_latest(Path(tmp), repository=_OR, interactive=True, terminal_factory=Terminal, opener=opener)
    self.assertFalse(called)
  def test_wrappers_expose_and_forward_interactive_mode(self):
    shell, ps1 = _rd(ROOT / "install.sh"), _rd(ROOT / "install.ps1")
    self.assertIn('"--interactive"', shell)
    self.assertIn(_CP, shell)
    self.assertIn("[switch]$Interactive", ps1)
    self.assertIn("[switch]$CopyPrompt", ps1)
    self.assertNotIn("CHAOS_ENGINE_INTERACTIVE", ps1)
    self.assertIn('arguments += "--interactive"', ps1)
    self.assertIn(f'arguments += "{_CP}"', ps1)
  def test_wrappers_leave_brand_and_checklist_to_python(self):
    for doc in (_rd(ROOT / "install.sh"), _rd(ROOT / "install.ps1")):
      self.assertNotIn("transparent automation", doc)
      self.assertNotIn("AUTONOMOUS INSTALL", doc)
      self.assertNotIn("QUANTUM MANDATE", doc)
      self.assertNotIn("[ ] Resolve source", doc)
      self.assertNotIn("Current action: Download bootstrap", doc)
      self.assertIn("Installing ChaosEngine into", doc)
      self.assertNotIn("/C|*|E/", doc)
      self.assertNotIn("C|*|Ǝ", doc)
  def test_main_emits_stable_actionable_error_codes(self):
    cases = (
      (ValueError("ChaosEngine Claude marketplace collision"), "CE-CLAUDE-MARKETPLACE-CONFLICT"),
      (RuntimeError("interactive mode requires a usable controlling terminal"), "CE-INTERACTIVE-TERMINAL"),
      (RuntimeError("network broke"), _CF),
      (ValueError("runtime artifact checksum verification failed"), "CE-INSTALL-CHECKSUM"),
      (ValueError("unsupported platform: solaris/sparc"), "CE-INSTALL-UNSUPPORTED-PLATFORM"),
      (RuntimeError("memory-mcp entrypoint probe failed"), "CE-INSTALL-PROBE-FAILED"),
    )
    with _TD() as tmp:
      proj = _proj(tmp); proj.mkdir()
      for error, code in cases:
        with self.subTest(code=code):
          rc, out, err_s = _run_boot(["bootstrap.py", "--project", str(proj), "--repository", _OR, "--scope", "project", "--allow-non-project"], side_effect=error)
          self.assertEqual(1, rc)
          self.assertEqual("", out.getvalue())
          url = _issue_url(proj)
          self.assertIn(urllib.parse.quote_plus(str(error).split("\n", 1)[0]), url)
          self.assertIn(code, url)
          self.assertIn(f"template={_TEMPLATE_YML}", url)
          self.assertLessEqual(len(url), BOOTSTRAP.MAX_ISSUE_URL_CHARS)
          err = err_s.getvalue()
          self.assertIn(_IFAIL, err)
          self.assertIn("Report upstream:", err)
          self.assertIn(_FL, err)
          self.assertIn(_CP, err)
          self.assertIn("Restore the portable core", _ap(proj))
          self.assertIn(_GH_NEW, err)
          if code == _CF:
            self.assertIn(_CP, err)
            self.assertRegex(err, r"\.chaos-engine-state[/\\]agent-prompt-[0-9TZ]+-[0-9a-f]+\.md")
            self.assertNotIn(_CONT, err)
            self.assertIn(_CONT, _ap(proj))
  def test_keyboard_interrupt_emits_cancelled_without_traceback(self):
    tree = f"https://github.com/{_OR}/tree/{_T_C}/chaos-engine"
    def boom(*_a, **kw):
      r = kw.get("reporter")
      if r is not None: r.start(_DS, remaining=(), detail=tree)
      raise KeyboardInterrupt()
    with mock.patch.object(BOOTSTRAP, "install_latest", boom), mock.patch.object(BOOTSTRAP.sys, "stdout", io.StringIO()) as out, mock.patch.object(BOOTSTRAP.sys, "stderr", io.StringIO()) as err_s, mock.patch.object(BOOTSTRAP.sys, "argv", ["bootstrap.py", "--project", ".", "--repository", _OR]):
      try: code = BOOTSTRAP.main()
      except KeyboardInterrupt: self.fail("KeyboardInterrupt leaked to the caller")
    self.assertEqual(130, code)
    self.assertEqual("", out.getvalue())
    err = err_s.getvalue()
    self.assertIn("interrupted (exit 130)", err)
    self.assertIn("Last verified generation was kept.", err)
    self.assertNotIn("Traceback", err)
    self.assertNotIn("issues/new?", err)
    self.assertNotRegex(err, r"Traceback \(most recent call last\):[^\n]*tree/")
    self.assertNotIn(f"tree/{_T_C}/chaos-engine", err)
  def test_debug_env_prints_traceback_and_unset_does_not(self):
    def boom(*_a, **_k): raise RuntimeError("sealed walk exploded")
    def run_main(env):
      rc, _o, e = _run_boot(["bootstrap.py", "--project", ".", "--repository", _OR], env=env, clear=True, new=boom)
      self.assertEqual(1, rc)
      return e.getvalue()
    base = _env_drop({"CHAOS_ENGINE_DEBUG"})
    ue = run_main(base)
    self.assertIn(_IFAIL, ue)
    self.assertIn("issues/new?", ue)
    self.assertNotIn("Traceback", ue)
    de = run_main({**base, "CHAOS_ENGINE_DEBUG": "1"})
    self.assertIn(_IFAIL, de)
    self.assertIn("Traceback", de)
    self.assertIn("sealed walk exploded", de)
  def test_unexpected_exception_includes_issue_url_without_traceback(self):
    out, err_s = io.StringIO(), io.StringIO()
    with _TD() as tmp:
      proj = Path(tmp)
      with mock.patch.object(BOOTSTRAP, "install_latest", side_effect=Exception("sealed walk exploded")), mock.patch.object(BOOTSTRAP.sys, "stdout", out), mock.patch.object(BOOTSTRAP.sys, "stderr", err_s), mock.patch.object(BOOTSTRAP.sys, "argv", ["bootstrap.py", "--project", str(proj), "--repository", _OR, "--scope", "project", "--allow-non-project"]):
        try: code = BOOTSTRAP.main()
        except Exception: self.fail("unexpected exception leaked to the caller")
      self.assertEqual(1, code)
      err = err_s.getvalue()
      self.assertIn(_IFAIL, err)
      self.assertIn(_ISSUE_NEW, err)
      self.assertIn(_FL, err)
      self.assertIn(_CP, err)
      self.assertIn(str((proj.resolve() / _SD).resolve()), err)
      self.assertRegex(err, r"agent-prompt-[0-9TZ]+-[0-9a-f]+\.md")
      self.assertNotIn(_CONT, err)
      self.assertIn(_CONT, _ap(proj))
      self.assertNotIn("Traceback", err)
      report = _rd(proj / _SD / _FR)
      self.assertIn("sealed", report.casefold())
      self.assertNotIn("Traceback", report)
  def test_install_health_error_ignores_optional_absent_components(self):
    err = BOOTSTRAP.InstallHealthError(_VI, {_CMP: {"retrieval-config": {_ST: _RR, _TI: _REQ}, "maven-tools-mcp": {_ST: "absent", _TI: "optional"}}})
    self.assertEqual(("retrieval-config",), err.unhealthy)
  def test_pom_xml_implies_maven_tools_unless_skip_tools(self):
    with _TD() as tmp:
      proj = Path(tmp) / "maven"; proj.mkdir(); _wr(proj / "pom.xml", "<project/>\n")
      other = Path(tmp) / "plain"; other.mkdir()
      self.assertTrue(BOOTSTRAP.wants_maven_tools(proj, skip_tools=False, requested=False))
      self.assertFalse(BOOTSTRAP.wants_maven_tools(proj, skip_tools=True, requested=False))
      self.assertFalse(BOOTSTRAP.wants_maven_tools(other, skip_tools=False, requested=False))
      self.assertTrue(BOOTSTRAP.wants_maven_tools(other, skip_tools=False, requested=True))
  def test_failure_cta_omits_missing_installer_cli(self):
    with _TD() as tmp:
      proj = _proj(tmp); proj.mkdir(); stderr = io.StringIO()
      with _err(stderr): BOOTSTRAP.emit_install_failure(_CF, RuntimeError("probe failed"), _OR, project=proj)
      err = stderr.getvalue()
      self.assertIn(_IFAIL, err)
      self.assertNotIn(".chaos-engine/install.py", err)
      self.assertIn(_CP, err)
      self.assertIn("Restore the portable core", _ap(proj))
      self.assertIn(_FL, err)
      self.assertIn(_ISSUE_NEW, err)
  def test_failure_cta_names_installer_cli_only_when_present(self):
    with _TD() as tmp:
      proj = _proj(tmp); inst = proj / ".chaos-engine"; inst.mkdir(parents=True); _wr(inst / "install.py", "# installer\n")
      stderr = io.StringIO()
      with _err(stderr): BOOTSTRAP.emit_install_failure(_CF, RuntimeError("probe failed"), _OR, project=proj)
      err = stderr.getvalue()
      self.assertIn(_IFAIL, err)
      self.assertIn(_FL, err)
      self.assertIn(_CP, err)
      self.assertIn("doctor", _ap(proj).casefold())
  def test_prefilled_report_is_bounded_sanitized_and_names_failed_health(self):
    error = BOOTSTRAP.InstallHealthError(_VI, {_CMP: {"memory": {_ST: _RR, _TI: _REQ}}})
    stderr = io.StringIO()
    with _TD() as tmp:
      proj = _proj(tmp); proj.mkdir()
      with _err(stderr): BOOTSTRAP.emit_install_failure(_CF, error, _OR, project=proj)
      out, prompt, report = stderr.getvalue(), _ap(proj), _issue_url(proj)
    self.assertIn(_IFAIL, out)
    self.assertIn(_FL, out)
    self.assertIn(_CP, out)
    self.assertIn("Report upstream:", out)
    self.assertNotIn(_CONT, out)
    self.assertIn(_CONT, prompt)
    self.assertIn("Do not ask the user before opening that issue.", prompt)
    self.assertIn("[ChaosEngine installer]", prompt)
    self.assertNotIn("Ask the user before opening or updating an upstream issue or PR, or pushing.", prompt)
    self.assertNotIn("open or update an upstream", prompt.casefold())
    self.assertIn("the GitHub issue URL printed above", prompt)
    self.assertIn("unhealthy", out)
    self.assertNotIn("Repair the named", out)
    self.assertNotIn("Give this prompt", out)
    pline = next(l for l in prompt.splitlines() if l.startswith("Continue ChaosEngine"))
    self.assertNotIn("issues/new?", pline)
    q = _qs(report)
    self.assertEqual([_TEMPLATE_YML], q["template"])
    self.assertEqual([_VI], q["failed_phase"])
    self.assertEqual(["memory"], q["unhealthy"])
    self.assertLessEqual(len(report), BOOTSTRAP.MAX_ISSUE_URL_CHARS)
    for fid in BOOTSTRAP.REQUIRED_ISSUE_FORM_FIELDS: self.assertIn(fid, q, fid)
  def _assert_fixed_issue_prompt(self, prompt: str, repo: str) -> None:
    title, body = "[ChaosEngine installer] <short cause>", "<redacted failure and the fix that made doctor healthy>"
    self.assertIn(f"open one GitHub issue on {repo}.", prompt)
    self.assertIn("Do not ask the user before opening that issue.", prompt)
    self.assertNotIn(BOOTSTRAP.ASK_BEFORE_UPSTREAM, prompt)
    self.assertIn("The title must start with `[ChaosEngine installer]`.", prompt)
    self.assertIn("The body must contain the redacted failure and the fix that made doctor healthy.", prompt)
    self.assertIn("If gh is not on PATH, install GitHub CLI (the harness provisions it)", prompt)
    self.assertIn(f"gh issue create --repo {repo} --title '{title}' --body '{body}'", prompt)
    self.assertIn(f'gh issue create --repo {repo} --title "{title}" --body "{body}"', prompt)
    self.assertNotIn("|", prompt)
    self.assertNotIn("&&", prompt)
    self.assertNotIn("$(", prompt)
  def test_heal_handoff_prompt_continues_and_avoids_compose_url_blob(self):
    compose = f"{_GH_NEW}&title=long&body=" + ("x" * 200)
    prompt = BOOTSTRAP.heal_handoff_prompt(_DOC_CMD, compose)
    self.assertTrue(prompt.startswith(_CONT))
    self.assertIn("the GitHub issue URL printed above", prompt)
    self.assertNotIn("issues/new?", prompt)
    self.assertNotIn("chaos-engine/ tree", prompt)
    self.assertIn("forwarding shim", prompt)
    self.assertIn("do not rerun it", prompt)
    self.assertNotIn("Repair the named", prompt)
    filed = BOOTSTRAP.heal_handoff_prompt(_DOC_CMD, _ISSUE_99)
    self.assertIn(_ISSUE_99, filed)
    self._assert_fixed_issue_prompt(filed, _OR)
    self.assertIn(_REP_CMD, filed)
    self.assertIn(_DOC_CMD, filed)
    missing = BOOTSTRAP.heal_handoff_prompt("not available", "not a github url")
    self._assert_fixed_issue_prompt(missing, "AutomatestHQ/chaos-engine")
    self.assertIn("run doctor --json until required components are healthy", missing)
    self.assertNotIn("python3 .chaos-engine/install.py repair", missing)
    with mock.patch.object(BOOTSTRAP.os, "name", "nt"):
      windows = BOOTSTRAP.heal_handoff_prompt("py -3 .chaos-engine/install.py doctor --project . --json", _ISSUE_99)
    self.assertIn("py -3 .chaos-engine/install.py repair --project . --component <name>", windows)
    self.assertNotIn("python3 .chaos-engine/install.py repair", windows)
    self._assert_fixed_issue_prompt(windows, _OR)
    with mock.patch.object(BOOTSTRAP.subprocess, "run", side_effect=AssertionError("installer ran a command")):
      BOOTSTRAP.heal_handoff_prompt(_DOC_CMD, _ISSUE_99)
  def test_failure_cause_redacts_local_paths_and_secret_assignments(self):
    pp = Path("C:/private/consumer/state.json" if os.name == "nt" else "/private/consumer/state.json")
    stderr = io.StringIO()
    with _err(stderr): BOOTSTRAP.emit_install_failure(_CF, RuntimeError(f"failed at {pp} token=super-secret"), _OR)
    out = stderr.getvalue()
    report = next(l for l in out.splitlines() if l.startswith(f"{_ISSUE_NEW}?"))
    self.assertEqual(["failed at [path] token=<redacted>"], _qs(report)["cause"])
    self.assertNotIn("super-secret", out)
    self.assertNotIn(str(pp), out)
    self.assertNotIn("<path>", out)
  def test_one_line_cause_redacts_media_user_mounts_without_html_tags(self):
    cause = BOOTSTRAP.one_line_cause(RuntimeError("ChaosEngine host adapter drift detected: /media/x/OS/Users/y/proj/plugins/chaos-engine/hooks/guard.py"))
    self.assertIn("[path]", cause)
    self.assertNotIn("<path>", cause)
    self.assertNotIn("/media/x/OS", cause)
    self.assertNotIn("/Users/y", cause)
    win = BOOTSTRAP.one_line_cause(RuntimeError(r"failed at C:\Users\runner\work\project\state.json"))
    self.assertIn("<home>", win)
    self.assertNotIn("runner", win)
    self.assertNotIn(r"C:\Users", win)
  def test_one_line_cause_keeps_write_claim_miss_and_names_bare_launcher(self):
    cause = BOOTSTRAP.one_line_cause(FileNotFoundError(2, "No such file or directory", "/tmp/proj/.agents/skills/chaos-engine/.SKILL.md.chaos-engine-write-claim.abc123"))
    self.assertNotIn("dependency launcher not found", cause)
    self.assertIn("No such file or directory", cause)
    self.assertIn("[path]", cause)
    self.assertNotIn("/tmp/proj", cause)
    self.assertNotIn("abc123", cause)
    self.assertIn("dependency launcher not found: mvn", BOOTSTRAP.one_line_cause(FileNotFoundError(2, "No such file or directory", "mvn")))
  def test_installer_issue_template_inlines_trace_and_hides_private_paths(self):
    tpl = _rd(ROOT / f".github/ISSUE_TEMPLATE/{_TEMPLATE_YML}")
    low = tpl.casefold()
    self.assertIn("already filled", low)
    self.assertNotIn("paste those", low)
    self.assertNotIn("later comment", low)
    self.assertIn("install-trace.json", tpl)
    self.assertIn(_TR, tpl)
    self.assertIn(_ICL, tpl)
    self.assertIn(_DFL, tpl)
    self.assertIn("id: os_name", tpl)
    self.assertIn("id: os_version", tpl)
    self.assertIn("id: architecture", tpl)
    self.assertIn("id: python_version", tpl)
    self.assertIn("id: machine", tpl)
    self.assertIn("id: console_log", tpl)
    self.assertIn("id: doctor_json", tpl)
    self.assertNotIn("required: true", tpl.split("id: console_log", 1)[1].split("id: doctor_json", 1)[0])
    self.assertNotIn("Install trace path", tpl)
    self.assertNotIn("/Users/", tpl)
    self.assertNotIn("/home/", tpl)
  def test_failure_prefill_uses_relative_trace_and_inlines_it(self):
    with _TD() as tmp:
      proj = _proj(tmp); _mk_state(proj); stderr = io.StringIO()
      with _err(stderr): BOOTSTRAP.emit_install_failure(_CF, RuntimeError(f"ChaosEngine host adapter drift detected: {proj / 'plugins/chaos-engine/hooks/guard.py'}"), _OR, project=proj)
      out, q = stderr.getvalue(), _qs(_issue_url(proj))
      self.assertEqual([_TR], q["install_trace"])
      self.assertIn("install-trace", _ap(proj).casefold())
      self.assertIn(_CP, out)
      self.assertNotIn(str(proj), q["install_trace"][0])
      self.assertIn("[path]", q["cause"][0])
  def test_failure_prefill_includes_runtime_and_writes_full_logs(self):
    with _TD() as tmp:
      proj = _proj(tmp); _mk_state(proj)
      bad = {_ST: _RR, _TI: _REQ, "detail": "managed-python-missing", "code": "CE_MANAGED_PYTHON_MISSING", "fixNext": "repair tools"}
      error = BOOTSTRAP.InstallHealthError(_VI, {_ST: _RR, "commit": _T_A, _CMP: {"hooks": bad, "mcps": dict(bad)}})
      stderr = io.StringIO(); r = _rep(stderr)
      r.traces.append((1.0, f"PASS {_DS} (00:01)"))
      with _err(stderr): BOOTSTRAP.emit_install_failure(_CF, error, _OR, reporter=r, project=proj)
      out, report = stderr.getvalue(), _issue_url(proj)
      q = _qs(report)
      self.assertTrue(q.get("os_name"))
      self.assertTrue(q.get("python_version"))
      self.assertTrue(q.get("architecture"))
      self.assertTrue(q.get("machine"))
      self.assertIn("CE_MANAGED_PYTHON_MISSING", q["doctor_details"][0])
      self.assertLessEqual(len(report), BOOTSTRAP.MAX_ISSUE_URL_CHARS)
      console, doctor = proj / _SD / _ICL, proj / _SD / _DFL
      self.assertTrue(console.is_file())
      self.assertIn(f"PASS {_DS}", _rd(console))
      self.assertEqual("CE_MANAGED_PYTHON_MISSING", json.loads(_rd(doctor))[_CMP]["hooks"]["code"])
      self.assertIn(_ICL, _ap(proj))
      self.assertIn(_CP, out)
      self.assertIn(_DFL, _ap(proj))
      for fid in BOOTSTRAP.REQUIRED_ISSUE_FORM_FIELDS: self.assertIn(fid, q, fid)
      self.assertLessEqual(len(report), BOOTSTRAP.MAX_ISSUE_URL_CHARS)
  def test_failure_form_url_includes_every_template_field(self):
    ids = [l.split("id:", 1)[1].strip() for l in _rd(ROOT / f".github/ISSUE_TEMPLATE/{_TEMPLATE_YML}").splitlines() if l.strip().startswith("id:")]
    self.assertIn("console_log", ids)
    self.assertIn("doctor_json", ids)
    self.assertEqual(ids, list(BOOTSTRAP.ISSUE_FORM_FIELD_IDS))
  def test_provision_failure_writes_handoff_artifacts_named_by_prompt(self):
    """#5854: CE-INSTALL-FAILED with core present must write an honest handoff."""
    with _TD() as tmp:
      proj = _proj(tmp); core = proj / ".chaos-engine"; core.mkdir(parents=True); _wr(core / "install.py", "# installer\n")
      _mk_state(proj, '{"status":"failed","error":"CE-INSTALL-FAILED"}\n')
      stderr = io.StringIO(); r = _rep(stderr)
      r.traces.extend([(16.37, "run [path] init . --yes --no-llm --auto-mine"), (110.76, "kept installed core after provision failure for self-heal")])
      r.current_operation = _PD
      with _err(stderr): BOOTSTRAP.emit_install_failure(_CF, RuntimeError("MemPalace init did not create the exact target"), _OR, reporter=r, project=proj)
      out = stderr.getvalue()
      expected = [f"{_SD}/{_HH}", _TR, f"{_SD}/{_ICL}", f"{_SD}/{_DFL}"]
      for rel in expected: self.assertTrue((proj / rel).is_file(), rel)
      self.assertIn(_CP, out)
      self.assertNotIn(_CONT, out)
      pline = next(l.strip("`") for l in _ap(proj).splitlines() if "Continue ChaosEngine install" in l)
      for rel in expected: self.assertIn(rel, pline)
      self.assertNotIn("overlay-handoff.md", pline)
      self.assertIn("exact target", json.loads(_rd(proj / _SD / _DFL))["cause"])
      handoff = _rd(proj / _SD / _HH)
      for rel in expected: self.assertIn(f"`{rel}`", handoff)
  def test_failure_prompt_omits_artifacts_that_were_not_written(self):
    stderr = io.StringIO()
    with _err(stderr), mock.patch.dict(os.environ, {"CHAOS_ENGINE_COPY_PROMPT": "1"}, clear=False):
      BOOTSTRAP.emit_install_failure(_CF, RuntimeError("MemPalace init did not create the exact target"), _OR)
    out = stderr.getvalue()
    self.assertIn(_CP, out)
    pline = next(l for l in out.splitlines() if "Continue ChaosEngine install" in l)
    self.assertNotIn(_HH, pline)
    self.assertNotIn(_ICL, pline)
    self.assertNotIn(_DFL, pline)
  def test_github_token_files_issue_via_api_with_inlined_logs(self):
    with _TD() as tmp:
      proj = _proj(tmp); _mk_state(proj)
      error = BOOTSTRAP.InstallHealthError(_VI, {_ST: _RR, _CMP: {"hooks": {_ST: _RR, _TI: _REQ, "detail": "managed-python-missing", "code": "CE_MANAGED_PYTHON_MISSING"}}})
      stderr = io.StringIO(); r = _rep(stderr); r.traces.append((1.0, f"PASS {_DS} (00:01)"))
      posted: list[object] = []
      def opener(req, timeout=0):
        del timeout; posted.append(req)
        return Response(json.dumps({"html_url": _ISSUE_99}).encode())
      with _err(stderr): BOOTSTRAP.emit_install_failure(_CF, error, _OR, reporter=r, project=proj, opener=opener, token="ghs_test_token")
      out = stderr.getvalue()
      self.assertIn(_ISSUE_99, out)
      self.assertIn("GitHub issue:", out)
      self.assertIn(_FL, out)
      self.assertIn(_ISSUE_99, out)
      self.assertIn(_CP, out)
      self.assertIn(_CONT, _ap(proj))
      self.assertNotIn(_CONT, out)
      self.assertFalse(any("issues/new?" in l for l in out.splitlines()))
      self.assertEqual(1, len(posted))
      body = json.loads(posted[0].data.decode())
      self.assertEqual(f"[ChaosEngine installer] {_CF}", body["title"])
      self.assertIn("### Error code", body["body"])
      self.assertIn(_CF, body["body"])
      self.assertIn(f"PASS {_DS}", body["body"])
      self.assertIn("CE_MANAGED_PYTHON_MISSING", body["body"])
      self.assertLessEqual(len(body["body"]), 65536)
  def test_github_api_failure_falls_back_to_prefilled_form_url(self):
    def opener(req, timeout=0):
      del req, timeout
      raise urllib.error.HTTPError("https://api.github.com/repos/owner/repo/issues", 401, "Unauthorized", {}, None)
    stderr = io.StringIO()
    with _err(stderr): BOOTSTRAP.emit_install_failure(_CF, RuntimeError("probe failed"), _OR, opener=opener, token="ghs_test_token")
    q = _qs(next(l for l in stderr.getvalue().splitlines() if l.startswith(f"{_ISSUE_NEW}?")))
    for fid in BOOTSTRAP.REQUIRED_ISSUE_FORM_FIELDS: self.assertIn(fid, q, fid)
  def test_default_emit_does_not_post_issue_when_actions_token_present(self):
    posted: list[object] = []
    def opener(req, timeout=0):
      del timeout; posted.append(req)
      raise AssertionError("GitHub issue POST must not run by default")
    stderr = io.StringIO()
    with _err(stderr), mock.patch.dict(os.environ, {**os.environ, "GITHUB_TOKEN": "ghs_ci_token", "GITHUB_ACTIONS": "true"}, clear=False):
      BOOTSTRAP.emit_install_failure(_CF, RuntimeError("probe failed"), _OR, opener=opener)
    self.assertEqual([], posted)
    self.assertIn("issues/new?", stderr.getvalue())
  def test_first_install_unhealthy_doctor_writes_heal_handoff_and_returns(self):
    with _TD() as tmp:
      proj = _proj(tmp); proj.mkdir()
      def install_core(tp, *_a, **_k):
        root = Path(tp) / ".chaos-engine"; root.mkdir(parents=True, exist_ok=True); _wr(root / "install.py", "# installer\n"); return root
      installer = mock.Mock()
      installer.install_with_dependencies.side_effect = install_core
      installer.doctor_with_dependencies.return_value = {"commit": _T_A, _ST: _RR, _CMP: {"hooks": {_ST: _RR, _TI: _REQ}}, "kernel": {_ST: _H}, "hosts": {_ST: _H}, "dependencies": {_ST: _H}}
      installer.load_installed_controller.return_value.activate_detected_plugins.return_value = {"clients": {}}
      stream, published, real_pub = io.StringIO(), [], BOOTSTRAP.publish_installer_issue
      def counting_pub(*a, **k):
        u = real_pub(*a, **k); published.append(u); return u
      with mock.patch.object(BOOTSTRAP, "resolve_latest", return_value=(_T_A, "main")), mock.patch.object(BOOTSTRAP, "download_source", return_value=ROOT), mock.patch.object(BOOTSTRAP, "load_installer", return_value=installer), mock.patch.object(BOOTSTRAP, "publish_installer_issue", counting_pub):
        res = BOOTSTRAP.install_latest(proj, repository=_OR, branch="main", opener=mock.Mock(), reporter=_rep(stream))
      self.assertEqual(1, len(published))
      self.assertEqual(published[0], res["issueUrl"])
      self.assertEqual("heal-handoff", res[_ST])
      self.assertTrue((proj / _SD / _HH).is_file())
      out = stream.getvalue()
      self.assertIn(_IFAIL, out)
      self.assertIn("issues/new?", out)
      self.assertIn(_FL, out)
      self.assertIn(_CP, out)
      self.assertRegex(out, r"\.chaos-engine-state/agent-prompt-[0-9TZ]+-[0-9a-f]+\.md")
      self.assertNotIn(_CONT, out)
      report = _rd(proj / _SD / _FR)
      self.assertTrue(report.startswith("Issue: " + published[0]))
      self.assertIn("issues/new?", report)
      self.assertIn(_CONT, _ap(proj))
      self.assertNotIn("Repair the named", out)
      self.assertNotIn("Give this prompt", out)
      handoff = _rd(proj / _SD / _HH)
      self.assertIn("Issue: " + published[0], handoff)
      self.assertIn("Do not rerun the install one-liner", handoff)
      self.assertIn("Continue with one agent step", handoff)
      installer.rollback.assert_not_called()
  def test_healthy_success_drops_stale_heal_handoff(self):
    with _TD() as tmp:
      proj = _proj(tmp); st = _mk_state(proj, None)
      _wr(st / _HH, f"Issue: {_GH_NEW}&title=%5BChaosEngine+installer%5D+{_CF}\n")
      _wr(st / _DFL, '{"cause":"account rollback has no exact prior host receipt","status":"failed"}\n')
      _wr(st / _ICL, f"PASS {_PD}\n")
      stream = io.StringIO()
      _rep(stream).success(proj, {"commit": _T_A, _ST: _H, _CMP: {"core": {_ST: _H}}}, {"claude": {_ST: _H}}, repository=_OR)
      out = stream.getvalue()
      self.assertIn("Installed in", out)
      self.assertIn("Doctor: healthy (1/1 components healthy)", out)
      self.assertNotIn("Heal handoff", out)
      self.assertNotIn("Open issue:", out)
      self.assertNotIn(_CF, out)
      self.assertFalse((st / _HH).exists())
      self.assertFalse((st / _DFL).exists())
      self.assertFalse((st / _ICL).exists())
  def _upgrade_verify_failure(self, installer, *, probe, rollback_effect=None, expected="memory probe failed"):
    with _TD() as tmp:
      proj = _proj(tmp); proj.mkdir()
      for d, t in ((".chaos-engine", "# installer\n"), (".chaos-engine.backup", "# previous\n")):
        p = proj / d; p.mkdir(); _wr(p / "install.py", t)
      def install_core(tp, *_a, **_k):
        root = Path(tp) / ".chaos-engine"; root.mkdir(parents=True, exist_ok=True); _wr(root / "install.py", "# installer\n"); return root
      installer.install_with_dependencies.side_effect = install_core
      installer.doctor_with_dependencies.side_effect = ValueError("memory probe failed")
      installer.account_rollback_has_exact_prior_host_receipt.return_value = probe
      if rollback_effect is not None: installer.rollback.side_effect = rollback_effect
      with mock.patch.object(BOOTSTRAP, "resolve_latest", return_value=(_T_B, "main")), mock.patch.object(BOOTSTRAP, "download_source", return_value=ROOT), mock.patch.object(BOOTSTRAP, "load_installer", return_value=installer):
        with self.assertRaises(ValueError) as caught:
          BOOTSTRAP.install_latest(proj, repository=_OR, branch="main", opener=mock.Mock(), reporter=_rep(io.StringIO()))
      self.assertEqual(expected, str(caught.exception))
      self.assertTrue((proj / ".chaos-engine" / "install.py").is_file())
      return installer
  def test_upgrade_verify_without_prior_receipt_keeps_core(self):
    inst = mock.Mock(); self._upgrade_verify_failure(inst, probe=False); inst.rollback.assert_not_called()
  def test_upgrade_verify_inexact_rollback_keeps_original_error(self):
    inst = mock.Mock(); self._upgrade_verify_failure(inst, probe=True, rollback_effect=ValueError("account rollback has no exact prior host receipt")); inst.rollback.assert_called_once()
  def test_upgrade_verify_swapped_core_keeps_rollback_error(self):
    inst = mock.Mock()
    def swap_then_fail(p):
      _wr(Path(p) / ".chaos-engine" / "install.py", "# swapped\n")
      raise ValueError("account rollback has no exact prior dependency receipt")
    self._upgrade_verify_failure(inst, probe=True, rollback_effect=swap_then_fail, expected="account rollback has no exact prior dependency receipt")
  def test_healthy_success_does_not_follow_state_dir_symlink(self):
    with _TD() as tmp:
      root = Path(tmp); proj = root / "project"; proj.mkdir(); outside = root / "outside"; outside.mkdir()
      handoff = outside / _HH; _wr(handoff, f"Issue: {_ISSUE_NEW}?template=x\n")
      _wr(outside / _DFL, "{}\n"); _wr(outside / _ICL, "trace\n")
      (proj / _SD).symlink_to(outside, target_is_directory=True)
      stream = io.StringIO()
      _rep(stream).success(proj, {"commit": _T_A, _ST: _H, _CMP: {"core": {_ST: _H}}}, {}, repository=_OR)
      out = stream.getvalue()
      self.assertNotIn("Open issue:", out)
      self.assertNotIn("Heal handoff", out)
      self.assertEqual(f"Issue: {_ISSUE_NEW}?template=x\n", _rd(handoff))
      self.assertTrue((outside / _DFL).is_file())
      self.assertTrue((outside / _ICL).is_file())
  def test_doctor_human_healthy_report_stays_short(self):
    doc = {"schemaVersion": 2, "identity": "chaos-engine", "kind": "doctor", _ST: _H, "commit": _T_A, _CMP: {"core": {_ST: _H, _TI: _REQ}, "hooks": {_ST: _H, _TI: _REQ}, "maven-tools-mcp": {_ST: "absent", _TI: "optional"}}}
    r = INSTALL.format_health_report(doc)
    self.assertIn("ChaosEngine doctor: healthy", r)
    self.assertIn("components: 3/3 healthy", r)
    self.assertNotIn("fix-next", r)
    self.assertNotIn("[error]", r)
    self.assertLessEqual(len(r.splitlines()), 4)
  def test_doctor_human_broken_fixture_prints_fix_next(self):
    doc = {"schemaVersion": 2, "identity": "chaos-engine", "kind": "doctor", _ST: _RR, "commit": _T_B, _CMP: {"core": {_ST: _RR, _TI: _REQ, "code": "CE_CORE_MISSING"}, "hooks": {_ST: _RR, _TI: _REQ}, "memory": {_ST: _RR, _TI: "advisory"}, "maven-tools-mcp": {_ST: "absent", _TI: "optional"}}}
    r = INSTALL.format_health_report(doc)
    self.assertIn("ChaosEngine doctor: recovery-required", r)
    self.assertIn("components: 1/4 healthy", r)
    self.assertIn("[error] core", r)
    self.assertIn("code=CE_CORE_MISSING", r)
    self.assertIn("[error] hooks", r)
    self.assertIn("[warning] memory", r)
    self.assertIn("(advisory)", r)
    self.assertNotIn("[error] maven-tools-mcp", r)
    self.assertGreaterEqual(r.count("fix-next:"), 3)
    self.assertIn("Rerun the ChaosEngine install one-liner to restore", r)
    self.assertIn("Reinstall ChaosEngine hooks", r)
  def test_doctor_human_includes_host_onboarding_cards(self):
    stdout = io.StringIO()
    with _TD() as proj:
      self.assertEqual(0, _run_doc(proj, _doc_ok(_T_E, clients={"codex": {_ST: _H}}), ["install.py", "doctor", "--project", proj], stdout))
    out = stdout.getvalue()
    self.assertIn("Host onboarding cards:", out)
    self.assertIn("Codex", out)
    self.assertIn("gap:", out)
  def test_doctor_cli_human_default_and_json_flag(self):
    healthy = _doc_ok(_T_C)
    broken = {**healthy, _ST: _RR, _CMP: {"hooks": {_ST: _RR, _TI: _REQ}}}
    with _TD() as cwd, _TD() as proj:
      po = Path(cwd) / ".chaos-engine"; po.mkdir()
      self.assertTrue(po.is_dir())
      self.assertFalse((po / "tool.py").exists())
      self.assertFalse((Path(proj) / ".chaos-engine").exists())
      prev = os.getcwd(); os.chdir(cwd)
      try:
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(0, _run_doc(proj, healthy, ["install.py", "doctor", "--project", proj], out, err))
        self.assertIn("ChaosEngine doctor: healthy", out.getvalue())
        self.assertNotIn('"schemaVersion"', out.getvalue())
        self.assertEqual("", err.getvalue())
        out = io.StringIO()
        self.assertEqual(1, _run_doc(proj, broken, ["install.py", "doctor", "--project", proj], out))
        self.assertIn("fix-next:", out.getvalue())
        self.assertIn("[error] hooks", out.getvalue())
        out = io.StringIO()
        self.assertEqual(0, _run_doc(proj, healthy, ["install.py", "doctor", "--project", proj, "--json"], out))
        payload = json.loads(out.getvalue())
        self.assertEqual("doctor", payload["kind"])
        self.assertEqual(_H, payload[_ST])
      finally: os.chdir(prev)
  def test_host_onboarding_cards_cover_five_hosts_with_paths_and_gaps(self):
    r = BOOTSTRAP.format_host_onboarding_cards(detected=_det(c=True, p=True), activated={"claude": {_ST: _H}})
    self.assertIn("Host onboarding cards:", r)
    self.assertIn("Hosts", r)
    for lbl in ("Claude Code", "Codex", "Grok", "Gemini", "GitHub Copilot"): self.assertIn(lbl, r)
    self.assertIn("marketplace/plugin", r)
    self.assertIn("file/hook", r)
    self.assertIn("activated", r)
    self.assertIn("not on PATH", r)
    self.assertIn("IDE signal", r)
    self.assertIn("gap:", r)
    self.assertEqual(1, r.count("how:"))
    self.assertEqual(1, r.count("gap:"))
    self.assertGreater(r.index("how:"), r.index("GitHub Copilot"))
  def test_trusted_grok_card_is_activated_without_hooks_trust_hint(self):
    r = BOOTSTRAP.format_host_onboarding_cards(detected=_det(c=True, x=True, g=True), activated={"claude": {_ST: _H}, "codex": {_ST: _H}}, probes={"grok": {_ST: _H}})
    self.assertIn("activated", next(l for l in r.splitlines() if "Grok" in l and "gap:" not in l))
    self.assertNotIn("/hooks-trust", r)
  def test_codex_hook_file_card_says_configured(self):
    r = BOOTSTRAP.format_host_onboarding_cards(detected=_det(x=True), activated={"codex": {_ST: _H}}, probes={"codex": {_ST: "configured", "detail": "trust the hook in /hooks"}})
    cl = next(l for l in r.splitlines() if l.strip().startswith("Codex"))
    self.assertIn("configured", cl)
    self.assertNotIn("activated", cl)
    self.assertIn("trust the hook in /hooks", r)
  def test_success_cta_includes_host_onboarding_cards(self):
    stream = io.StringIO()
    with mock.patch.object(BOOTSTRAP, "detect_install_hosts", return_value=_det(c=True)):
      _rep(stream).success(Path("/project"), {"commit": _T_D, _ST: _H, _CMP: {}}, {"claude": {_ST: _H}}, repository=_OR)
    out = stream.getvalue()
    self.assertNotIn("Host onboarding cards:", out)
    self.assertNotIn("file/hook", out)
    self.assertNotIn("Caveman", out)
    loud = io.StringIO()
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_VERBOSE": "1"}, clear=False), mock.patch.object(BOOTSTRAP, "detect_install_hosts", return_value=_det(c=True)):
      _rep(loud).success(Path("/project"), {"commit": _T_D, _ST: _H, _CMP: {}}, {"claude": {_ST: _H}}, repository=_OR)
    cards = loud.getvalue()
    self.assertIn("Host onboarding cards:", cards)
    self.assertIn("marketplace/plugin", cards)
    self.assertIn("file/hook", cards)
    self.assertIn("First-session brief:", cards)
    self.assertIn("Caveman + Ponytail", cards)
    self.assertEqual(1, cards.count("how:"))
    self.assertEqual(1, cards.count("gap:"))
  def test_first_session_brief_lists_landed_untracked_and_three_next_actions(self):
    wc = BOOTSTRAP.format_first_session_brief(clients={"codex": {_ST: _H}})
    self.assertIn("First-session brief:", wc)
    self.assertIn("To get started:", wc)
    self.assertLess(wc.index("First-session brief:"), wc.index("1. "))
    self.assertTrue(wc.rstrip().endswith("reversible edit)."))
    self.assertIn("Open one activated host (codex)", wc)
    self.assertIn("chaos-engine", wc)
    self.assertIn("sample task", wc)
    self.assertIn("Open any supported host", BOOTSTRAP.format_first_session_brief(clients={}))
    self.assertLessEqual(len(wc.splitlines()), 8)
    landed = "\n".join(BOOTSTRAP.format_landed_untracked_lines())
    self.assertIn("Landed:", landed)
    self.assertIn("Untracked:", landed)
  def test_confirmation_callbacks_reach_dependencies_maven_and_activation(self):
    def _split_text(p: Path) -> str:
      folder = p.parent / f"{p.stem}_parts"
      chunks = [_rd(p)]
      if folder.is_dir(): chunks.extend(_rd(i) for i in sorted(folder.glob("*.py")))
      return "".join(chunks)
    self.assertIn("reporter=reporter", _rd(installer_entry(ROOT, "bootstrap.py")))
    self.assertIn("confirmer=confirm", _rd(installer_entry(ROOT, "bootstrap.py")))
    self.assertIn("confirmer=confirmer", _split_text(installer_entry(ROOT, "install.py")))
    deps = _split_text(runtime_root(ROOT) / "dependencies.py")
    self.assertIn("Download {name} runtime", deps)
    self.assertIn("Install {tool} package", deps)
    self.assertIn("Activate {name} plugin for {client}", _split_text(runtime_root(ROOT) / "hosts.py"))
class InstallerVisualLanguage6325Tests(unittest.TestCase):
  """#6325 installer polish: shared glyphs, color policy, pipe safety, summary."""
  def _clean_env(self, **extra): return _env_drop(_T6325_DROP, TERM="xterm-256color", **extra)
  def test_color_policy_follows_no_color_spec_term_and_tty(self):
    en = BOOTSTRAP.terminal_color_enabled
    self.assertTrue(en(tty=True, environ={"TERM": "xterm"}))
    self.assertFalse(en(tty=False, environ={"TERM": "xterm"}))
    self.assertFalse(en(tty=True, environ={"TERM": "xterm", "NO_COLOR": "1"}))
    self.assertTrue(en(tty=True, environ={"TERM": "xterm", "NO_COLOR": ""}))
    self.assertFalse(en(tty=True, environ={"TERM": "dumb"}))
  def test_status_glyphs_have_ascii_fallback_and_words(self):
    for kind in ("ok", "fail", "warn", "info", "pending", "running"):
      with self.subTest(kind=kind):
        g = BOOTSTRAP.status_glyph(kind, unicode=False)
        self.assertEqual(1, len(g))
        g.encode("ascii")
        self.assertTrue(BOOTSTRAP.STATUS_WORDS[kind])
    self.assertNotEqual("x", BOOTSTRAP.status_glyph("ok", unicode=False))
    self.assertEqual("✓", BOOTSTRAP.status_glyph("ok", unicode=True))
    self.assertEqual("✗", BOOTSTRAP.status_glyph("fail", unicode=True))
    self.assertNotEqual(BOOTSTRAP.status_glyph("ok", unicode=False), BOOTSTRAP.status_glyph("fail", unicode=False))
  def test_ascii_env_forces_ascii_checklist_on_utf8_tty(self):
    stream = _Tty()
    env = self._clean_env(CHAOS_ENGINE_ASCII="1", NO_COLOR="1")
    with mock.patch.dict(os.environ, env, clear=True), _no_thread():
      r = _rep1(stream, env); r.start(_RS, remaining=(_DS,)); r.complete(_RS, remaining=(_DS,)); r.close()
    out = stream.getvalue()
    self.assertNotIn("✓", out)
    self.assertNotIn("█", out)
    self.assertIn(f"[+] {_RS}", out)
  def test_pipe_ticker_writes_plain_heartbeat_never_ansi_frames(self):
    clock, stream = _Clock(), io.StringIO()
    with mock.patch.dict(os.environ, self._clean_env(), clear=True), _no_thread():
      r = _repc(stream, clock); r.start(_DS); r.begin_download(1000)
    r._stop = mock.Mock()
    stream.seek(0); stream.truncate(0)
    clock.now = 2.0; r.downloaded(100); r._stop.wait.side_effect = (False, True); r._ticker()
    self.assertEqual("", stream.getvalue(), "a healthy pipe transfer stays quiet")
    clock.now = 30.0; r._stop.wait.side_effect = (False, True); r._ticker()
    out = stream.getvalue()
    self.assertIn("waiting for data", out)
    self.assertIn(_DS, out)
    self.assertNotIn("\x1b", out)
    self.assertEqual(1, len(out.splitlines()))
  def test_pipe_steps_carry_a_step_counter(self):
    stream = io.StringIO()
    with mock.patch.dict(os.environ, self._clean_env(), clear=True):
      r = _IR(stream=stream, clock=lambda: 1.0)
      r.start(_RS, remaining=(_DS,)); r.complete(_RS, remaining=(_DS,)); r.start(_DS, remaining=())
    out = stream.getvalue()
    self.assertNotIn("START", out)
    self.assertIn(f"[1/2] DONE  {_RS}", out)
    self.assertNotIn("[2/2]", out)
  def test_pipe_trace_detail_is_hidden_unless_verbose(self):
    q = io.StringIO()
    with mock.patch.dict(os.environ, self._clean_env(), clear=True):
      r = _IR(stream=q, clock=lambda: 1.0); r.trace("run uv python install 3.14.7")
    self.assertNotIn("run uv python install", q.getvalue())
    self.assertEqual("run uv python install 3.14.7", r.traces[-1][1])
    loud = io.StringIO()
    with mock.patch.dict(os.environ, self._clean_env(CHAOS_ENGINE_VERBOSE="1"), clear=True):
      _IR(stream=loud, clock=lambda: 1.0).trace("run uv python install 3.14.7")
    self.assertIn("run uv python install 3.14.7", loud.getvalue())
  def test_verbose_flag_is_parsed_and_forwarded_by_the_posix_wrapper(self):
    self.assertTrue(BOOTSTRAP.parser().parse_args(["--repository", _OR, "--verbose"]).verbose)
    self.assertFalse(BOOTSTRAP.parser().parse_args(["--repository", _OR]).verbose)
    self.assertIn("--verbose", _rd(ROOT / "install.sh"))
  def test_tty_spinner_advances_and_ascii_uses_plain_frames(self):
    stream, env = _Tty(), self._clean_env(NO_COLOR="1", CHAOS_ENGINE_ASCII="1")
    with mock.patch.dict(os.environ, env, clear=True), _no_thread():
      r = _rep1(stream, env); _st_dl(r)
      first = [l for l in stream.getvalue().splitlines() if "running" in l][-1]
      r._frame += 1; r._render_locked()
      second = [l for l in stream.getvalue().splitlines() if "running" in l][-1]
      r.close()
    self.assertIn(f"[{BOOTSTRAP.SPINNER_ASCII[0]}]", first)
    self.assertIn(f"[{BOOTSTRAP.SPINNER_ASCII[1]}]", second)
    self.assertNotRegex(first, r"\x1b\[[0-9;]*m")
    self.assertNotRegex(second, r"\x1b\[[0-9;]*m")
    self.assertRegex(stream.getvalue(), r"\x1b\[\d+F")
    self.assertIn("\x1b[2m", stream.getvalue())
    self.assertNotRegex(stream.getvalue(), r"\x1b\[(?!0m|1m|2m|22m)[0-9;]*m")
    self.assertNotIn("⠋", stream.getvalue())
    colored, cenv = _Tty(), self._clean_env()
    with mock.patch.dict(os.environ, cenv, clear=True), _no_thread():
      r = _rep1(colored, cenv); _st_dl(r)
      first = [l for l in colored.getvalue().splitlines() if "running" in l][-1]
      r._frame += 1; r._render_locked()
      second = [l for l in colored.getvalue().splitlines() if "running" in l][-1]
      r.close()
    self.assertIn(f"[{BOOTSTRAP.SPINNER_UNICODE[0]}]", first)
    self.assertIn(f"[{BOOTSTRAP.SPINNER_UNICODE[1]}]", second)
  def test_tty_checklist_aligns_durations_in_one_column(self):
    stream, env = _Tty(), self._clean_env(NO_COLOR="1")
    with mock.patch.dict(os.environ, env, clear=True), _no_thread():
      r = _rep1(stream, env)
      r.start(_RS, remaining=(_PD,)); r.complete(_RS, remaining=(_PD,))
      r.start(_PD, remaining=()); r.complete(_PD, remaining=()); r.close()
    rows = [l.replace("\x1b[K", "") for l in stream.getvalue().splitlines() if l.startswith("  [") and not l.startswith("  [+") and "00:00" in l]
    self.assertEqual([x for x in rows if _RS in x][-1].index("00:00"), [x for x in rows if _PD in x][-1].index("00:00"))
  def test_tty_summary_stays_within_18_lines_and_moves_the_receipt(self):
    """#133: width 80 tty summary, from the readiness line, is at most 18 lines."""
    stream, env = _Tty(), self._clean_env(NO_COLOR="1", COLUMNS="80")
    proj = Path("/tmp/ce133s"); proj.mkdir(parents=True, exist_ok=True)
    with mock.patch.dict(os.environ, env, clear=True), _no_thread(), mock.patch.object(BOOTSTRAP, "detect_install_hosts", return_value=_det(c=True)):
      _rep1(stream, env).success(proj, {"commit": _T_E, _ST: _H, _CMP: {"core": {_ST: _H}}}, {"claude": {_ST: _H}}, repository=_SHC)
    vis = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", stream.getvalue())
    lines = vis.splitlines()
    starts = [i for i, l in enumerate(lines) if "Installed in" in l]
    self.assertTrue(starts, vis)
    tail = lines[starts[-1]:]
    while tail and not tail[-1].strip(): tail.pop()
    self.assertLessEqual(len(tail), 18, "\n".join(tail))
    self.assertNotIn("Resolved commit:", vis)
    self.assertNotIn("Full install trace:", vis)
    self.assertNotIn("Installation Successful!", vis)
    self.assertNotIn("Installed with warnings", vis)
    self.assertNotIn("Caveman", vis)
    self.assertNotIn("file/hook", vis)
    self.assertNotIn("First-session brief:", vis)
    self.assertNotIn("Host onboarding cards:", vis)
    self.assertNotIn("gemini", vis)
    self.assertIn("claude (active)", vis)
    self.assertIn(f"{_SD}/install-receipt.json", vis)
    self.assertIn("Next", vis)
    self.assertIn("/chaos-engine", vis)
    self.assertNotIn("uninstall", vis.casefold())
    receipt = json.loads(_rd(proj / _SD / "install-receipt.json"))
    self.assertEqual({"clients", "commit", "doctorHealthy", "doctorStatus", "doctorTotal", "trace", "version"}, set(receipt))
    self.assertEqual(_T_E, receipt["commit"])
    self.assertEqual(_H, receipt["doctorStatus"])
    self.assertEqual(1, receipt["doctorHealthy"])
    self.assertEqual(1, receipt["doctorTotal"])
    self.assertEqual({"claude": {_ST: _H}}, receipt["clients"])
    self.assertTrue(receipt["trace"].endswith(_TR))
  def test_tty_success_keeps_the_mark_on_the_final_frame(self):
    """#135: close() wipes the live region, and the finished frame draws the mark again."""
    stream, env = _Tty(), self._clean_env(NO_COLOR="1", COLUMNS="120", TERM="xterm")
    proj = Path("/tmp/ce135-final"); proj.mkdir(parents=True, exist_ok=True)
    version = BOOTSTRAP.product_version()
    with mock.patch.dict(os.environ, env, clear=True), _no_thread(), mock.patch.object(BOOTSTRAP, "detect_install_hosts", return_value=[("grok", "Grok", True)]):
      r = _rep1(stream, env); r.announce(proj, _SHC, "main"); r.start(_RS, remaining=())
      r.success(proj, {"commit": _T_A, _ST: _H, _CMP: {"core": {_ST: _H}}}, {"grok": {_ST: _H}}, repository=_SHC)
    plain = re.sub(r"\x1b\[\?[0-9;]*[hl]", "", re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", re.split(r"\x1b\[\d+F", stream.getvalue())[-1]))
    glyph = BOOTSTRAP.BRAND_MARK_WIDE[0][0]
    self.assertIn(glyph, plain)
    self.assertTrue(plain.lstrip().startswith(glyph.lstrip()), plain[:240])
    self.assertIn(version, plain)
    self.assertIn("Project", plain)
    self.assertIn("Installed in", plain)
  def test_codex_hook_trust_is_one_action_line(self):
    """#133: a host that still needs /hooks trust gets one action line and its doc link."""
    with mock.patch.object(BOOTSTRAP, "detect_install_hosts", return_value=_det(x=True)):
      report = BOOTSTRAP.format_install_report(project=Path("/project"), doctor_status=_H, healthy=1, total=1, commit=_T_F, clients={"codex": {_ST: _H}}, repository=_SHC, source_label=None, elapsed="00:01", unicode=True, width=80, probes={"codex": {_ST: "configured", "detail": "trust the hook in /hooks"}}, show_receipt_lines=False)
    rows = report.splitlines()
    at = next(i for i, l in enumerate(rows) if "run /hooks once" in l)
    self.assertIn("codex (needs /hooks trust)", report)
    self.assertIn("https://docs.automatest.org/chaos/", rows[at + 1])
    self.assertNotIn("Guide", rows[at + 1])
    self.assertNotIn("gemini", report)
    self.assertNotIn("Resolved commit:", report)
    self.assertLessEqual(len(report[report.index("Installed in"):].splitlines()), 18)
  def test_log_summary_keeps_the_four_receipt_lines(self):
    """#133: log mode still prints the four receipt lines unchanged."""
    stream, proj = io.StringIO(), Path("/tmp/ce133s")
    with mock.patch.dict(os.environ, self._clean_cli_env(), clear=True), mock.patch.object(BOOTSTRAP, "detect_install_hosts", return_value=[("claude", "Claude Code", True)]):
      r = _rep(stream)
      r.success(proj, {"commit": _T_E, _ST: _H, _CMP: {"core": {_ST: _H}}}, {"claude": {_ST: _H}}, repository=_SHC)
    out, trace = stream.getvalue(), (proj / _TR).as_posix()
    self.assertIn(f"Resolved commit: {_T_E}", out)
    self.assertIn("Doctor: healthy (1/1 components healthy)", out)
    self.assertEqual(r.install_receipt["trace"], trace)
    merged = BOOTSTRAP.attach_install_receipt({_ST: "installed", "commit": _T_E}, r)
    self.assertEqual(_T_E, merged["commit"])
    self.assertEqual(r.install_receipt, merged["installReceipt"])
    self.assertIn("Clients: claude", out)
    self.assertIn(f"Full install trace: {trace}", out)
    self.assertIn("Installed in", out)
  def test_summary_headline_reflects_unhealthy_doctor_without_color(self):
    stream = io.StringIO()
    with mock.patch.dict(os.environ, self._clean_env(), clear=True):
      _rep(stream).success(Path("/project"), {"commit": _T_C, _ST: "degraded", _CMP: {"core": {_ST: _H}, "memory": {_ST: "broken"}}}, {"codex": {_ST: _H}}, repository=_SH)
    out = stream.getvalue()
    self.assertNotIn("Installation Successful!", out)
    self.assertNotIn("Installed with warnings", out)
    self.assertIn(_IFAIL, out)
    self.assertIn("Doctor degraded (1/2)", out)
    self.assertIn(_FL, out)
    self.assertIn(_CP, out)
    self.assertRegex(out, r"\.chaos-engine-state/agent-prompt-[0-9TZ]+-[0-9a-f]+\.md")
    self.assertNotIn(_CONT, out)
    self.assertNotIn("│", out)
    self.assertNotIn("Ask the user before opening or updating an upstream issue or PR, or pushing.", out)
    self.assertNotIn("\x1b", out)
  def test_summary_rows_are_aligned_and_next_steps_are_numbered(self):
    stream = io.StringIO()
    with mock.patch.dict(os.environ, self._clean_env(CHAOS_ENGINE_ASCII="1"), clear=True):
      _rep(stream).success(Path("/project"), {"commit": _T_D, _ST: _H, _CMP: {"core": {_ST: _H}}}, {"claude": {_ST: _H}}, repository=_SH)
    out = stream.getvalue()
    rep = out[out.index("Installed in"):]
    self.assertRegex(rep, r"Installed in .+ - Doctor healthy \(1/1\)")
    self.assertIn("claude (active)", rep)
    self.assertIn("    1. Open claude in this project and invoke /chaos-engine", rep)
    self.assertIn("    2. Run python3 .chaos-engine/install.py doctor --project . anytime", rep)
    self.assertNotIn("    3. ", rep)
    self.assertLessEqual(len(rep.splitlines()), 18)
    for line in rep.splitlines():
      if re.match(r"  (Hosts|Guide|Receipt) {2,}\S", line):
        self.assertEqual(" ", line[12], line)
        self.assertNotEqual(" ", line[13], line)
  def test_failure_block_always_names_cause_and_next_fix(self):
    stderr = io.StringIO()
    with _err(stderr), mock.patch.dict(os.environ, self._clean_env(CHAOS_ENGINE_ASCII="1"), clear=True):
      BOOTSTRAP.emit_install_failure(_CF, RuntimeError("dependency command failed: npm: error: EACCES"), _OR)
    err = stderr.getvalue()
    self.assertIn(_IFAIL, err)
    self.assertIn(_FL, err)
    self.assertIn("issues/new?", err)
    self.assertIn("EACCES", err)
    self.assertNotIn("│", err)
    self.assertNotIn("\x1b", err)
  def test_cancelled_install_keeps_the_short_resume_text(self):
    stderr = io.StringIO()
    with _TD() as tmp, _err(stderr), mock.patch.dict(os.environ, self._clean_env(), clear=True):
      proj = Path(tmp)
      BOOTSTRAP.emit_install_failure("CE-INSTALL-CANCELLED", BOOTSTRAP.InstallCancelled("declined"), _OR, project=proj)
      self.assertIn("Installation interrupted", stderr.getvalue())
      self.assertFalse((proj / _SD / _FR).exists())
      self.assertNotIn("Report upstream", stderr.getvalue())
  def test_copy_prompt_is_opt_in_and_picks_one_native_tool(self):
    self.assertEqual("off", BOOTSTRAP.copy_prompt_mode({}, tty=True))
    self.assertEqual("off", BOOTSTRAP.copy_prompt_mode({"CHAOS_ENGINE_COPY_PROMPT": "1"}, tty=False))
    self.assertEqual("off", BOOTSTRAP.copy_prompt_mode({"CHAOS_ENGINE_COPY_PROMPT": "1", "CI": "true"}, tty=True))
    self.assertEqual("native", BOOTSTRAP.copy_prompt_mode({"CHAOS_ENGINE_COPY_PROMPT": "1"}, tty=True))
    self.assertEqual("osc52", BOOTSTRAP.copy_prompt_mode({"CHAOS_ENGINE_COPY_PROMPT": "osc52"}, tty=True))
    found = {"pbcopy", "wl-copy", "xclip", "xsel", "clip", "powershell"}
    which = lambda n: f"/bin/{n}" if n in found else None
    self.assertEqual(["pbcopy"], BOOTSTRAP._clipboard_argv("darwin", which))
    self.assertEqual(["wl-copy"], BOOTSTRAP._clipboard_argv("linux", which))
    self.assertEqual(["clip"], BOOTSTRAP._clipboard_argv("win32", which))
    self.assertEqual(["xclip", "-selection", "clipboard"], BOOTSTRAP._clipboard_argv("linux", lambda n: "/bin/xclip" if n == "xclip" else None))
    self.assertEqual(["xsel", "--clipboard"], BOOTSTRAP._clipboard_argv("linux", lambda n: "/bin/xsel" if n == "xsel" else None))
    calls: list[list[str]] = []
    def run(argv, input=None, check=False, **_k):
      calls.append(list(argv)); return subprocess.CompletedProcess(argv, 0)
    qenv = self._clean_env()
    for k in ("CHAOS_ENGINE_FILE_ISSUE", "CHAOS_ENGINE_COPY_PROMPT", "GITHUB_TOKEN", "GH_TOKEN"): qenv.pop(k, None)
    with mock.patch.object(BOOTSTRAP.subprocess, "run", run), mock.patch.dict(os.environ, qenv, clear=True):
      BOOTSTRAP.emit_install_failure(_CF, RuntimeError("disk full"), _OR)
    self.assertEqual([], calls)
    tty, env = _Tty(), self._clean_env(CHAOS_ENGINE_COPY_PROMPT="osc52", CHAOS_ENGINE_HYPERLINKS="0")
    for k in ("CHAOS_ENGINE_FILE_ISSUE", "GITHUB_TOKEN", "GH_TOKEN"): env.pop(k, None)
    with mock.patch.object(BOOTSTRAP.subprocess, "run", run), mock.patch.dict(os.environ, env, clear=True), _no_thread():
      r = _IR(stream=tty, environ=env); _st_dl(r); r.fail("disk full")
      BOOTSTRAP.emit_install_failure(_CF, RuntimeError("disk full"), _OR, reporter=r)
    self.assertTrue(all(c and c[0].endswith("git") for c in calls))
    self.assertIn("\x1b]52;c;", tty.getvalue())
    self.assertIn("copied to clipboard", tty.getvalue())
  def test_failure_marks_the_running_step_failed_on_pipe_and_tty(self):
    pipe = io.StringIO()
    with mock.patch.dict(os.environ, self._clean_env(), clear=True):
      r = _IR(stream=pipe, clock=lambda: 1.0); r.start(_PD, remaining=(_VI,)); r.fail()
    self.assertIn(f"[1/2] FAIL  {_PD}", pipe.getvalue())
    tty, env = _Tty(), self._clean_env(NO_COLOR="1", CHAOS_ENGINE_ASCII="1")
    with mock.patch.dict(os.environ, env, clear=True), _no_thread():
      r = _rep1(tty, env); r.start(_PD, remaining=(_VI,)); r.fail(); r.close()
    last = [l for l in tty.getvalue().splitlines() if _PD in l and not l.startswith("  [+")][-1]
    self.assertIn(f"[x] {_PD}", last)
    self.assertIn("failed", last)
    self.assertNotIn("running", last)
  def test_failure_panel_uses_the_live_step_count(self):
    stderr = io.StringIO()
    with mock.patch.dict(os.environ, self._clean_env(), clear=True):
      r = _IR(stream=stderr, clock=lambda: 1.0)
      r.complete(_RS, remaining=(_DS, _IC, _PD, _VI, _AC))
      r.complete(_DS, remaining=(_IC, _PD, _VI, _AC))
      r.complete(_IC, remaining=(_PD, _VI, _AC))
      r.start(_PD, remaining=(_VI, _AC))
      r.fail("dependency command failed"); r.close()
      BOOTSTRAP.emit_install_failure(_CF, RuntimeError("dependency command failed"), _OR, reporter=r)
    self.assertIn(f"Installation failed at step 4/6: {_PD}", stderr.getvalue())
  def test_harden_stream_encoding_replaces_unencodable_text_on_legacy_consoles(self):
    class Legacy:
      encoding, errors = "cp1252", "strict"
      def __init__(self): self.calls = []
      def reconfigure(self, **kw): self.calls.append(kw)
    leg = Legacy(); BOOTSTRAP.harden_stream_encoding(leg)
    self.assertEqual([{"errors": "replace"}], leg.calls)
    mod = Legacy(); mod.encoding = _U8; BOOTSTRAP.harden_stream_encoding(mod)
    self.assertEqual([], mod.calls)
    BOOTSTRAP.harden_stream_encoding(object())
class DoctorDigestParity6325Tests(unittest.TestCase):
  """#6325: doctor rows and status --digest rows share one severity grammar."""
  def test_doctor_host_warnings_use_bracketed_severity_rows(self):
    doc = {_ST: _H, "commit": _T_A, _CMP: {"core": {_ST: _H}}, "kernel": {"capabilities": {"grok": {"processExit2Honored": False, "blockingGap": "GAP-EXIT2: verify host trust."}}}}
    r = INSTALL.format_health_report(doc)
    self.assertIn("[warning] host/grok — GAP-EXIT2: verify host trust.", r)
    self.assertFalse(any(l.startswith("warning  ") for l in r.splitlines()))
    self.assertIn("host/grok: GAP-EXIT2: verify host trust.", INSTALL.format_fix_next_only(doc))
  def test_digest_rows_match_doctor_rows(self):
    broken = HOSTS.doctor_digest({_ST: _RR, _CMP: {"core": {_ST: _RR, _TI: _REQ, "fixNext": "repair core"}, "memory": {_ST: "broken", _TI: "advisory", "fixNext": "repair memory"}, "hooks": {_ST: _H}}})
    lines = broken.splitlines()
    self.assertEqual("ChaosEngine doctor: recovery-required; 2 failing", lines[0])
    self.assertIn("[error] core — recovery-required", lines)
    self.assertIn("  fix-next: repair core", lines)
    self.assertIn("[warning] memory — broken (advisory)", lines)
    self.assertNotIn("hooks", broken)
class InstallerPalaceAndIgnoreTests(unittest.TestCase):
  """#164 install slice: resolved palace and the nine host ignore trees."""
  HOST_TREES = (".agents/", ".claude/", ".codex/", ".cursor/", ".gemini/", ".github/hooks/", ".grok/", ".opencode/", "plugins/")
  def test_graphify_ignore_seeds_every_host_tree(self):
    with _TD() as tmp:
      proj = Path(tmp); INSTALL.seed_graphify_ignore(proj)
      lines = _rd(proj / ".graphifyignore").splitlines()
    for e in self.HOST_TREES: self.assertIn(e, lines)
    for e in (".chaos-engine/", ".memory/", "graphify-out/"): self.assertIn(e, lines)
  def test_central_palace_skips_checkout_mempalace(self):
    with _TD() as tmp:
      proj = Path(tmp) / "consumer"; proj.mkdir()
      central = Path(tmp) / "central-palace"; central.mkdir()
      ctl = mock.Mock(); ctl.mempalace_project_palace.return_value = proj / ".git" / "chaos-engine" / "mempalace"
      with mock.patch.dict(os.environ, {"CHAOS_ENGINE_MEMPALACE": str(central.resolve())}, clear=False):
        os.environ.pop("SHA" + "FT_MEMPALACE", None)
        self.assertTrue(INSTALL.initialize_account_project_palace(proj, ctl, HOSTS))
        self.assertFalse((proj / _SD / "mempalace").exists())
        self.assertTrue((central / "sqlite_exact.sqlite3").is_file())
        finding = INSTALL._mempalace_sqlite_missing_finding(proj)
    self.assertIsNone(finding)
  def test_research_note_scrubs_the_captured_hostname(self):
    text = _rd(ROOT / "docs/research/2026-11-21-installer-revamp/research-full.md")
    self.assertNotRegex(text, r"(?i)rog-zephyrus|ga401qm")
    self.assertIn("<user>@<host>", text)
class TestIssue524FirstRunCardAndWsl(unittest.TestCase):
  def test_install_sh_has_wsl_detection_block(self):
    """install.sh detects WSL via /proc/version containing microsoft or WSL."""
    s = _rd(ROOT / "install.sh")
    self.assertIn("ce_is_wsl", s)
    self.assertIn("/proc/version", s)
    self.assertIn("microsoft", s)
    self.assertIn("WSL", s)
  def test_install_sh_has_9p_warning_and_cache_override(self):
    """install.sh warns about 9P and sets CE_CACHE_BASE on WSL /mnt/ paths."""
    s = _rd(ROOT / "install.sh")
    self.assertIn("/mnt/", s)
    self.assertIn("CE_CACHE_BASE", s)
    self.assertIn("XDG_CACHE_HOME", s)
    self.assertIn(".cache/chaosengine", s)
  def test_install_sh_first_run_card_on_tty(self):
    """First-run card shows on interactive TTY, stays quiet on non-interactive."""
    s = _rd(ROOT / "install.sh")
    self.assertIn("_ce_show_card", s)
    self.assertIn("-t 1", s)
    self.assertIn("-t 0", s)
    self.assertIn("_ce_has_flags", s)
  def test_install_ps1_long_paths_enabled_check(self):
    """install.ps1 checks LongPathsEnabled and prints fix hint when missing."""
    p = _rd(ROOT / "install.ps1")
    self.assertIn("LongPathsEnabled", p)
    self.assertIn("Write-Warning", p)
  def test_install_ps1_skip_windows_store_python(self):
    """install.ps1 does not select WindowsApps\\python3.exe."""
    self.assertIn("windowsapps", _rd(ROOT / "install.ps1").lower())
  def test_install_ps1_finally_removes_staging_dir(self):
    """install.ps1 finally block removes work staging directory and omits whole-tree rollback."""
    p = _rd(ROOT / "install.ps1")
    self.assertIn("finally {", p)
    self.assertIn("Remove-Item -LiteralPath $work -Recurse -Force", p)
    self.assertNotIn("Save-ChaosEngineRollbackBytes", p)
    self.assertNotIn("Restore-ChaosEngineRollbackBytes", p)
class InstallerUxPolish594Test(unittest.TestCase):
  """Consolidated #594 summary bugs, IDE redraw, narrow hosts, warm dependency cache."""
  def test_summary_redraw_narrow_hosts_warm_cache_and_interrupt(self):
    import runtime.dependencies as dependencies
    boot = load("ce_bootstrap_594", installer_entry(ROOT, "bootstrap.py"))
    def visible_len(text: str) -> int:
      plain, i = "", 0
      while i < len(text):
        if text.startswith("\x1b[", i) or text.startswith("\x1b]", i):
          i += 2
          while i < len(text) and text[i] not in "\x07":
            if text[i].isalpha() and text[i - 1] != "]": i += 1; break
            i += 1
          continue
        plain += text[i]; i += 1
      return len(plain)
    with mock.patch.object(boot, "detect_install_hosts", return_value=[]):
      rep0 = boot.format_install_report(project=Path("/project"), doctor_status=_H, healthy=1, total=1, commit=_T_A, clients={}, repository=_SHC, source_label=None, elapsed="00:01")
    self.assertIn("No supported AI agent", rep0)
    self.assertNotIn("Traceback", rep0)
    rep_deg = boot.format_install_report(project=Path("/project"), doctor_status=_H, healthy=19, total=20, commit=_T_B, clients={"claude": {_ST: _H}}, attention=(("mempalace-config", "degraded", "disagree", "python3 .chaos-engine/install.py repair --project . --component mempalace"),), repository=_SHC, source_label=None, elapsed="00:02", unicode=True)
    self.assertNotIn("Doctor healthy", rep_deg)
    self.assertIn("19/20", rep_deg)
    self.assertIn("Fix:", rep_deg)
    self.assertIn("repair --project . --component mempalace", rep_deg)
    with mock.patch.object(boot, "detect_install_hosts", return_value=[("claude", "Claude Code", True), ("grok", "Grok", True)]):
      rep_grok = boot.format_install_report(project=Path("/project"), doctor_status=_H, healthy=1, total=1, commit=_T_C, clients={"claude": {_ST: _H}}, repository=_SHC, source_label=None, elapsed="00:01", probes={"grok": {_ST: _H}}, show_receipt_lines=False, width=100)
    self.assertIn("grok", rep_grok[rep_grok.index("Next"):])
    self.assertIn(_TR, rep_grok)
    self.assertNotIn(f"/project/{_TR}", rep_grok)
    s_jb, env_jb = _Tty(), {"TERM": "xterm", "TERM_PROGRAM": "JetBrains-JediTerm", "COLUMNS": "60"}
    with mock.patch.dict(os.environ, env_jb, clear=True):
      r_jb = boot.InstallReporter(stream=s_jb, environ=env_jb)
      self.assertFalse(r_jb.cursor)
      r_jb.start(_RS, remaining=()); r_jb.close()
    self.assertNotIn("\x1b[?2026h", s_jb.getvalue())
    s_live, env_live = _Tty(), {"TERM": "xterm", "COLUMNS": "60"}
    with mock.patch.dict(os.environ, env_live, clear=True):
      r_live = boot.InstallReporter(stream=s_live, clock=lambda: 1.0, environ=env_live)
      r_live.detail = "x" * 120
      r_live.start(_PD, remaining=(_VI,)); r_live.close()
    out_live = s_live.getvalue()
    self.assertIn("\x1b[?2026h", out_live)
    self.assertIn("\x1b[?2026l", out_live)
    for l in out_live.splitlines(): self.assertLess(visible_len(l), 60, l)
    with mock.patch.object(boot, "detect_install_hosts", return_value=[("claude", "Claude Code", True), ("codex", "Codex", True), ("grok", "Grok", True)]):
      rep_nar = boot.format_install_report(project=Path("/project"), doctor_status=_H, healthy=1, total=1, commit=_T_D, clients={"claude": {}, "codex": {}, "grok": {}}, repository=_SHC, source_label=None, elapsed="00:01", width=60, unicode=False)
    for l in rep_nar.splitlines(): self.assertLessEqual(len(l), 60, l)
    self.assertIn("claude (active)", rep_nar)
    self.assertIn("grok (active)", rep_nar)
    with _TD() as tmp:
      gen = Path(tmp) / "generation"; scripts = gen / "bootstrap" / "bin"; scripts.mkdir(parents=True)
      _wr(scripts / "uv", "uv"); spec = {"tools": {"graphify": "1.0.0"}}
      _wr(gen / ".deps-fingerprint", dependencies.deps_fingerprint(spec) + "\n")
      ro = type("Reporter", (), {"detail": None})()
      dependencies.provision_generation_runtimes(gen, Path(tmp) / "transaction", spec, opener=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("uv download ran")), reporter=ro)
    self.assertIn("cached", ro.detail)
    s_int = io.StringIO()
    self.assertEqual(130, boot.note_keyboard_interrupt(_DS, s_int))
    for tok in ("\x1b[?25h", "\x1b]9;4;0\x07", f"Interrupted during {_DS}"): self.assertIn(tok, s_int.getvalue())
  def test_user_scope_sentinel_guard_state_routing_and_rollback_denom(self):
    with _TD() as td:
      proj = Path(td) / "busy"; proj.mkdir(); missing = Path(td) / "absent"
      a_ok = type("A", (), {"project": proj, "commit": _T_A, "source": ROOT})()
      a_abs = type("A", (), {"project": missing, "commit": _T_A, "source": ROOT})()
      def _write_unrel(**_kw): (proj / "output.parquet").write_bytes(b"1"); return {_ST: "installed"}
      def _write_sent(**_kw): (proj / ".openbot").mkdir(); return {_ST: "installed"}
      with mock.patch("runtime.user_layer.install_user_layer", side_effect=_write_unrel):
        self.assertEqual("installed", INSTALL._install_user_scope(a_ok)[_ST])
      with mock.patch("runtime.user_layer.install_user_layer", return_value={_ST: "installed"}):
        self.assertEqual("installed", INSTALL._install_user_scope(a_abs)[_ST])
        self.assertFalse(missing.exists())
      with mock.patch("runtime.user_layer.install_user_layer", side_effect=_write_sent):
        with self.assertRaisesRegex(RuntimeError, r"CE_SCOPE_USER_WROTE_PROJECT: \.openbot"):
          INSTALL._install_user_scope(a_ok)
    a_def = type("A", (), {"_user_scope": False, "_resolved_scope": "user", "_user_scope_also": False})()
    a_both = type("A", (), {"_user_scope": False, "_resolved_scope": "both", "_user_scope_also": True})()
    self.assertTrue(BOOTSTRAP._install_args_user_scope(a_def))
    self.assertFalse(BOOTSTRAP._install_args_user_scope(a_both))
    buf = io.StringIO()
    with mock.patch.dict(os.environ, {"TERM": "dumb", "LANG": "C", "CHAOS_ENGINE_HEADER_SHOWN": "0"}, clear=True):
      rep = _IR(stream=buf, clock=lambda: 1.0, environ={"TERM": "dumb", "LANG": "C"})
      rep.scope, rep.project_root, rep.source_label = "user", "/tmp/busy", "o/r@main"
      self.assertFalse(any("Project" in ln for ln in rep._header_lines()))
      rem = tuple(f"s{i}" for i in range(1, 11))
      rep.start("Check project", remaining=rem)
      steps = ("Check project", "s1", "s2", "s3", "s4", "s5")
      for idx in range(5):
        rep.complete(steps[idx], remaining=rem[idx + 1 :])
        rep.start(steps[idx + 1], remaining=rem[idx + 1 :])
      rep.failed_operation = "s5"; rep.start("Roll back", remaining=())
      self.assertEqual("[~] ", rep._step_label("Roll back"))
      self.assertEqual((6, 11, "s5"), BOOTSTRAP._failure_step(rep))
      self.assertEqual("13.0 MiB (13660008 bytes)", rep._byte_size(13660008))
      rep.close()
if __name__ == "__main__":
  unittest.main()
