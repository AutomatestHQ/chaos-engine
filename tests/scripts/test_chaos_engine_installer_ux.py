from __future__ import annotations

import sys

import importlib.util
import inspect
import io
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import unittest
import unittest.mock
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


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


class InstallerUxTests(unittest.TestCase):
    def test_reporter_brand_is_first_and_pipe_output_is_durable(self):
        stream = io.StringIO()
        clock = iter((10.0, 12.0, 12.0, 15.0)).__next__
        env = {"TERM": "xterm", "COLUMNS": "80", "LANG": "C.UTF-8"}
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=clock, environ=env)
            reporter.start("Resolve source", remaining=("Download source",))
            reporter.complete("Resolve source", remaining=("Download source",))
        output = stream.getvalue()
        self.assertNotIn("transparent automation", output)
        self.assertNotIn("AUTONOMOUS INSTALL", output)
        self.assertIn("ChaosEngine", output)
        self.assertNotIn("QUANTUM MANDATE", output)
        self.assertGreaterEqual(output.split("DONE", 1)[0].count("\n"), 3)
        self.assertNotIn("START ", output)
        self.assertIn("DONE  Resolve source", output)
        self.assertNotIn("\r", output)
        self.assertNotIn("\x1b", output)

    def test_reporter_uses_fixed_height_checklist_for_tty(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        stream = Tty()
        environment = {key: value for key, value in os.environ.items() if key not in {"NO_COLOR", "CI", "GITHUB_ACTIONS", "CHAOS_ENGINE_JSON", "CHAOS_ENGINE_QUIET", "CHAOS_ENGINE_COLOR", }}
        environment["TERM"] = "xterm"
        environment["COLORTERM"] = "truecolor"
        with unittest.mock.patch.dict(os.environ, environment, clear=True), unittest.mock.patch.object(BOOTSTRAP.InstallReporter, "_enable_windows_vt", return_value=True):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=lambda: 1.0, environ=environment)
            try:
                reporter.start("Download source", remaining=("Install core",), detail="https://example.invalid/source", )
                output = stream.getvalue()
                self.assertNotIn("transparent automation", output)
                self.assertNotIn("AUTONOMOUS INSTALL", output)
                self.assertIn("ChaosEngine", output)
                self.assertIn("\x1b[38;2;255;59;77m", output)
                running = next(line for line in output.splitlines() if "running" in line)
                self.assertNotIn("38;2;", running)
                self.assertIn("\x1b[36m", running)
                self.assertNotIn("\x1b[34m", output)
                self.assertIn("[", output)
                self.assertIn("Download source", output)
                self.assertIn("running", output)
                self.assertIn("Install core", output)
                self.assertIn("Elapsed 00:00", output)
                self.assertNotIn("Trace (last", output)
                self.assertNotIn("\n  Status\n", output)
                self.assertIn("└─", output)
                self.assertRegex(output, r"0/2")
                self.assertNotIn("ETA calculating", output)
                self.assertNotIn("Current action:", output)
                self.assertIn("\x1b[", output)
            finally:
                reporter.close()
        self.assertFalse(any(thread.name == "chaos-engine-installer" for thread in threading.enumerate()))

    def test_live_and_pipe_announce_use_aligned_project_source(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        pipe = io.StringIO()
        pipe_env = {"TERM": "xterm", "COLUMNS": "80", "LANG": "C.UTF-8"}
        with unittest.mock.patch.dict(os.environ, pipe_env, clear=True):
            reporter = BOOTSTRAP.InstallReporter(stream=pipe, clock=lambda: 1.0, environ=pipe_env)
            reporter.announce(Path("/project"), "ShaftHQ/SHAFT_ENGINE", "main")
        pipe_out = pipe.getvalue()
        self.assertIn("Project", pipe_out)
        self.assertIn("Source", pipe_out)
        self.assertIn("ShaftHQ/SHAFT_ENGINE@main", pipe_out)
        self.assertNotIn("Install root:", pipe_out)
        self.assertNotIn("\x1b", pipe_out)
        dumb = io.StringIO()
        dumb_env = {"TERM": "dumb", "COLUMNS": "80", "LANG": "C.UTF-8"}
        with unittest.mock.patch.dict(os.environ, dumb_env, clear=True):
            reporter = BOOTSTRAP.InstallReporter(stream=dumb, clock=lambda: 1.0, environ=dumb_env)
            reporter.announce(Path("/project"), "ShaftHQ/SHAFT_ENGINE", "main")
        version = (BOOTSTRAP._local_git_version(ROOT) or (ROOT / "VERSION").read_text(encoding="utf-8").strip())  # #475
        self.assertEqual(f"[ChaosEngine {version}] ShaftHQ/SHAFT_ENGINE@main\n", dumb.getvalue(), )

        stream = Tty()
        environment = {key: value for key, value in os.environ.items() if key != "NO_COLOR"}
        environment["TERM"] = "xterm"
        with unittest.mock.patch.dict(os.environ, environment, clear=True), unittest.mock.patch.object(
            BOOTSTRAP.InstallReporter, "_enable_windows_vt", return_value=True
        ), unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            tty = BOOTSTRAP.InstallReporter(stream=stream, clock=lambda: 1.0)
            tty.announce(Path("/project"), "owner/repo", "main")
            tty.start("Download source")
            tty.close()
        live = stream.getvalue()
        self.assertIn("Project", live)
        self.assertNotIn("Trace (last", live)
        self.assertNotIn("Install root:", live)

    def test_narrow_tty_announce_keeps_ansi_reset_on_project_source(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        stream = Tty()
        environment = {key: value for key, value in os.environ.items() if key not in {"NO_COLOR", "FORCE_COLOR", "CI", "GITHUB_ACTIONS", "CHAOS_ENGINE_JSON", "CHAOS_ENGINE_QUIET", "CHAOS_ENGINE_COLOR", "COLORTERM", }}
        environment.update({"TERM": "xterm", "COLUMNS": "100"})
        with unittest.mock.patch.dict(os.environ, environment, clear=True), unittest.mock.patch.object(
            BOOTSTRAP.InstallReporter, "_enable_windows_vt", return_value=True
        ), unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=lambda: 1.0, environ=environment)
            reporter.announce(Path("/very/long/project/path"), "owner/very-long-repo", "main")
            reporter.close()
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
        reporter = BOOTSTRAP.InstallReporter(stream=pipe, clock=lambda: 1.0)
        reporter.announce(Path("/project"), "ShaftHQ/SHAFT_ENGINE", "main")
        self.assertNotIn("\x1b", pipe.getvalue())

    def test_ticker_updates_elapsed_each_second_during_blocking_work(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        stream = Tty()
        environment = {key: value for key, value in os.environ.items() if key not in {"CI", "GITHUB_ACTIONS", "CHAOS_ENGINE_JSON", "CHAOS_ENGINE_QUIET", }}
        environment.update({"TERM": "xterm", "NO_COLOR": "1"})
        with unittest.mock.patch.object(os.environ, environment, clear=True) if False else unittest.mock.patch.dict(os.environ, environment, clear=True):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, environ=environment)
            try:
                reporter.start("Verify installation")
                deadline = time.monotonic() + 6
                while (len(set(re.findall(r"Elapsed 00:0[1-9]", stream.getvalue()))) < 2 and time.monotonic() < deadline):
                    time.sleep(0.05)
            finally:
                reporter.close()
        output = stream.getvalue()
        ticks = []
        for match in re.findall(r"Elapsed 00:(\d\d)", output):
            val = int(match)
            if not ticks or ticks[-1] != val:
                ticks.append(val)
        non_zero = [t for t in ticks if t >= 1]
        self.assertGreaterEqual(len(non_zero), 2, output)
        self.assertEqual(non_zero, sorted(non_zero), output)

    def test_tty_reporter_honors_plain_and_ascii_fallbacks_and_width(self):
        class NarrowAsciiTty(io.StringIO):
            encoding = "ascii"

            def isatty(self):
                return True

        stream = NarrowAsciiTty()
        with unittest.mock.patch.dict(os.environ, {"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "38"}):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=lambda: 1.0)
            try:
                reporter.start("Download source", detail="https://example.invalid/a/very/long/source")
            finally:
                reporter.close()
        output = stream.getvalue()
        self.assertNotIn("\x1b", output)
        self.assertNotIn("✓", output)
        self.assertNotIn("transparent automation", output)
        self.assertNotIn("AUTONOMOUS INSTALL", output)
        self.assertIn("ChaosEngine", output)
        self.assertNotIn("https:\n//", output)
        for line in output.splitlines():
            if BOOTSTRAP.line_may_exceed_width(line):
                continue
            self.assertLessEqual(len(line), 38, line)

    def test_narrow_width_is_one_identity_line(self):
        lines = BOOTSTRAP.brand_lines(width=27, color=False, unicode=False)
        self.assertEqual(1, len(lines))
        self.assertTrue(lines[0].startswith("[ChaosEngine"))
        self.assertLessEqual(len(lines[0]), 27)
        self.assertNotIn("C|*|E", lines[0])
        version = (BOOTSTRAP._local_git_version(ROOT) or (ROOT / "VERSION").read_text(encoding="utf-8").strip())  # #475
        full = f"[ChaosEngine {version}]"
        self.assertEqual(full, lines[0])
        self.assertEqual(len(full), len(lines[0]))
        self.assertNotEqual(BOOTSTRAP.brand_lines(width=25, color=False, unicode=False), BOOTSTRAP.brand_lines(width=26, color=False, unicode=False), )

        class NarrowTty(io.StringIO):
            def isatty(self):
                return True

        stream = NarrowTty()
        environment = {key: value for key, value in os.environ.items() if key not in {"CHAOS_ENGINE_BRAND_SHOWN", "NO_COLOR"}}
        environment.update({"TERM": "xterm", "COLUMNS": "20", "NO_COLOR": "1"})
        with unittest.mock.patch.dict(os.environ, environment, clear=True), unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=lambda: 1.0, environ=environment)
            reporter.start("Resolve source", remaining=())
            reporter.close()
        output = stream.getvalue()
        self.assertIn("[ChaosEngine", output)
        self.assertNotIn("C|*|E", output)
        self.assertNotIn("Ǝ", output)
        self.assertIn("ChaosEngine", output)

    def test_wide_brands_follow_the_svg_mark_and_keep_a_red_core(self):
        # #135 / #706: unified 9x15 half-block mark rendered horizontally >= 64, stacked 32..63.
        wide = BOOTSTRAP.brand_lines(width=80, color=False, unicode=True)
        stacked = BOOTSTRAP.brand_lines(width=50, color=False, unicode=True)
        narrow = BOOTSTRAP.brand_lines(width=30, color=False, unicode=True, repository="ShaftHQ/chaosengine-harness", ref="main", sha="0123456789abcdef0123456789abcdef01234567", )
        for index, (glyphs, _mask) in enumerate(BOOTSTRAP.BRAND_MARK_WIDE):
            self.assertTrue(wide[index].startswith("  " + glyphs), wide[index])
        for index, (glyphs, _mask) in enumerate(BOOTSTRAP.BRAND_MARK_STACK):
            self.assertEqual(glyphs, stacked[index])
        self.assertEqual(1, len(narrow))
        self.assertTrue(narrow[0].startswith("[ChaosEngine "))
        self.assertLessEqual(len(narrow[0]), 30)
        self.assertTrue(narrow[0].endswith("…"))
        full = BOOTSTRAP.brand_lines(width=120, color=False, unicode=False, repository="ShaftHQ/chaosengine-harness", ref="main", sha="0123456789abcdef0123456789abcdef01234567", )
        self.assertEqual(1, len(full))
        self.assertIn("ShaftHQ/chaosengine-harness@main", full[0])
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
        beside = BOOTSTRAP.brand_lines(width=120, color=False, unicode=True, header=["Project demo", "Source origin"], )
        gap = " " * BOOTSTRAP.mark_clear_space(BOOTSTRAP.BRAND_MARK_WIDE)
        self.assertIn(gap + "Project demo", beside[4])
        self.assertEqual(BOOTSTRAP.mark_clear_space(BOOTSTRAP.BRAND_MARK_WIDE), gap.count(" "))

    def test_wide_header_omits_chaos_engine_wordmark(self):
        """The version sits vertically centered beside the 9x15 mark. The frame does not print CHAOS ENGINE."""
        version = (BOOTSTRAP._local_git_version(ROOT) or (ROOT / "VERSION").read_text(encoding="utf-8").strip())  # #475
        scans = [glyphs.rstrip() for glyphs, _mask in BOOTSTRAP.BRAND_WORDMARK_WIDE]
        self.assertTrue(scans and all(scans))
        self.assertIn(BOOTSTRAP.BRAND_WORDMARK_WIDE[0][0][:1], {"█", "▛"})
        for width in (32, 60, 64, 80, 120, 200):
            lines = BOOTSTRAP.brand_lines(width=width, color=False, unicode=True)
            blob = "\n".join(lines)
            self.assertNotIn("CHAOS ENGINE", blob)
            self.assertIn(version, blob)
        wide = BOOTSTRAP.brand_lines(width=80, color=False, unicode=True, header=["Project demo", "Source origin"], )
        self.assertIn("ChaosEngine " + version, wide[3])
        self.assertIn("Project demo", wide[4])
        self.assertNotEqual("", wide[3].strip())
        self.assertNotEqual("", wide[4].strip())
        for width in (32, 63):
            stacked = BOOTSTRAP.brand_lines(width=width, color=False, unicode=True)
            self.assertNotIn("CHAOS ENGINE", "\n".join(stacked))
            self.assertTrue(any(version in line for line in stacked), stacked)
            for glyphs, _mask in BOOTSTRAP.BRAND_MARK_STACK:
                self.assertIn(glyphs, stacked)
        narrow = BOOTSTRAP.brand_lines(width=31, color=False, unicode=True)
        self.assertEqual(1, len(narrow))
        self.assertIn("[ChaosEngine", narrow[0])
        self.assertNotIn("CHAOS ENGINE", narrow[0])
        ascii_wide = BOOTSTRAP.brand_lines(width=120, color=False, unicode=False)
        self.assertEqual(1, len(ascii_wide))
        self.assertIn("[ChaosEngine", ascii_wide[0])
        self.assertNotIn("CHAOS ENGINE", ascii_wide[0])

    def test_embedded_version_mirrors_version_and_checkout_derives_head(self):
        pin = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        source = (installer_entry(ROOT, "bootstrap.py")).read_text(encoding="utf-8")
        self.assertIn(f'_EMBEDDED_VERSION = "{pin}"', source)
        version = BOOTSTRAP._local_git_version(ROOT) or pin  # #475: HEAD beats the pin
        self.assertEqual(version, BOOTSTRAP.product_version())
        with unittest.mock.patch.object(BOOTSTRAP.Path, "read_text", side_effect=OSError):
            self.assertEqual(version, BOOTSTRAP.product_version())
        self.assertIn(version, BOOTSTRAP.identity_line(version=version))
        wide = BOOTSTRAP.brand_lines(width=120, color=False, unicode=True)
        self.assertIn(version, "\n".join(wide))

    def test_download_progress_uses_measured_bytes_and_rolling_rate(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        class Clock:
            def __init__(self):
                self.now = 0.0

            def __call__(self):
                return self.now

        clock = Clock()
        stream = Tty()
        with unittest.mock.patch.dict(os.environ, {"TERM": "xterm"}), unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=clock)
            try:
                reporter.start("Download source", remaining=("Install core",))
                reporter.begin_download(1000, detail="source files")
                self.assertNotIn("calculating", stream.getvalue())
                clock.now = 1.0
                reporter.downloaded(250)
                clock.now = 2.0
                reporter.downloaded(250)
                reporter._render_locked()
                output = stream.getvalue()
                self.assertIn("250 B/s", output)
                self.assertIn("Elapsed", output)
                self.assertNotRegex(output, r"remaining \d{2}:\d{2}")
                self.assertNotIn("ETA calculating", output)
                self.assertNotIn("Current action:", output)
            finally:
                reporter._stop.set()
                reporter._thread = None

    def test_download_keeps_pending_stages_and_completed_durations_without_remaining_time(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        class Clock:
            now = 0.0

            def __call__(self):
                return self.now

        clock = Clock()
        stream = Tty()
        with unittest.mock.patch.dict(os.environ, {"TERM": "xterm", "NO_COLOR": "1"}), unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=clock)
            try:
                reporter.start("Resolve source", remaining=("Download source", "Install core", "Verify installation"), )
                clock.now = 4.0
                reporter.complete("Resolve source", remaining=("Download source", "Install core", "Verify installation"), )
                reporter.start("Download source", remaining=("Install core", "Verify installation"))
                reporter.begin_download(1000)
                clock.now = 5.0
                reporter.downloaded(250)
                clock.now = 6.0
                reporter.downloaded(250)
                reporter._render_locked()
                output = stream.getvalue()
                self.assertRegex(output, r"Resolve source +00:04")  # #6325: aligned duration column
                self.assertIn("Install core", output)
                self.assertIn("Verify installation", output)
                self.assertIn("250 B/s", output)
                self.assertIn("Elapsed", output)
                self.assertNotRegex(output, r"remaining \d{2}:\d{2}")
                self.assertNotIn("ETA calculating", output)
            finally:
                reporter._stop.set()
                reporter._thread = None

    def test_stalled_transfer_waits_without_stale_speed_or_remaining_time(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        class Clock:
            now = 0.0

            def __call__(self):
                return self.now

        clock = Clock()
        stream = Tty()
        with unittest.mock.patch.dict(os.environ, {"TERM": "xterm"}), unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=clock)
            try:
                reporter.start("Download source", remaining=("Install core",))
                reporter.begin_download(1000)
                clock.now = 1.0
                reporter.downloaded(250)
                clock.now = 2.0
                reporter.downloaded(250)
                stream.seek(0)
                stream.truncate(0)
                clock.now = 11.0
                reporter._render_locked()
                output = stream.getvalue()
                self.assertIn("waiting for data", output)
                self.assertIn("Elapsed", output)
                self.assertNotRegex(output, r"remaining \d{2}:\d{2}")
                self.assertNotIn("250 B/s", output)
            finally:
                reporter._stop.set()
                reporter._thread = None

    def test_progress_never_renders_remaining_time_as_bytes_advance(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        class Clock:
            now = 0.0

            def __call__(self):
                return self.now

        clock = Clock()
        stream = Tty()
        with unittest.mock.patch.dict(os.environ, {"TERM": "xterm"}), unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=clock)
            try:
                reporter.start("Resolve source", remaining=("Download source", "Install core"))
                clock.now = 4.0
                reporter.complete("Resolve source", remaining=("Download source", "Install core"))
                reporter.start("Download source", remaining=("Install core",))
                reporter.begin_download(1000)
                clock.now = 5.0
                reporter.downloaded(500)
                first = stream.getvalue()
                clock.now = 7.0
                reporter.downloaded(1)
                second = stream.getvalue()
                for output in (first, second):
                    self.assertNotRegex(output, r"remaining \d{2}:\d{2}")
                    self.assertNotIn("ETA calculating", output)
            finally:
                reporter._stop.set()
                reporter._thread = None

    def test_redirected_stalled_transfer_emits_waiting_heartbeat(self):
        class Clock:
            now = 0.0

            def __call__(self):
                return self.now

        clock = Clock()
        stream = io.StringIO()
        with unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=clock)
            reporter.start("Download source")
            reporter.begin_download(1000)
        self.assertIsNotNone(reporter._thread)
        reporter._stop.set()
        reporter._thread = None
        clock.now = 1.0
        reporter.downloaded(250)
        clock.now = 2.0
        reporter.downloaded(250)
        reporter._render_locked()
        self.assertRegex(stream.getvalue(), r"250 B/s|Elapsed")
        stream.seek(0)
        stream.truncate(0)
        clock.now = 11.0
        reporter._stop = unittest.mock.Mock()
        reporter._stop.wait.side_effect = (False, True)
        reporter._ticker()
        output = stream.getvalue()
        self.assertIn("waiting for data", output)
        self.assertNotRegex(output, r"remaining \d{2}:\d{2}")
        self.assertNotIn("B/s", output)

    def test_success_cta_reports_agent_session_and_user_guide_on_stderr(self):
        stream = io.StringIO()
        reporter = BOOTSTRAP.InstallReporter(stream=stream)
        reporter.start("Activate clients")
        reporter.complete("Activate clients")
        commit = "a" * 40
        reporter.success(
            Path("/project"),
            {"commit": commit, "status": "healthy", "components": {"memory": {"status": "healthy"}, "core": {"status": "healthy"}, }, },
            {"codex": {"status": "healthy"}, "claude": {"status": "healthy"}},
            repository="ShaftHQ/SHAFT_ENGINE",
        )
        output = stream.getvalue()
        self.assertLess(output.index("DONE  Activate clients"), output.index("Installed in"))
        self.assertIn("Installed in", output)
        self.assertNotIn("Installation Successful!", output)
        self.assertNotIn("You can now start a new agent session using Codex, Claude, Grok, Gemini, or Copilot", output)
        self.assertIn(f"Resolved commit: {commit}", output)
        self.assertIn("Doctor: healthy (2/2 components healthy)", output)
        self.assertIn("Clients: claude, codex", output)
        self.assertIn("https://shafthq.github.io/docs/agentic/chaos-engine", output)
        self.assertIn(f"Full install trace: {Path('/project/.chaos-engine-state/install-trace.json').as_posix()}", output, )
        self.assertNotIn("Owned managed dependencies", output)
        self.assertNotIn("Continue working in", output)
        self.assertNotIn("To get started:", output)
        self.assertNotIn("First-session brief:", output)
        self.assertNotIn("Landed: portable core", output)
        self.assertNotIn("Caveman", output)
        self.assertIn("invoke /chaos-engine", output)
        self.assertIn("doctor --project . anytime", output)
        self.assertNotIn("uninstall", output.casefold())
        self.assertNotIn("\x1b[", output)
        self.assertNotIn("\r", output)
        report = output[output.index("Installed in"):]
        self.assertLessEqual(len(report.splitlines()), 18)

    def test_success_counts_compatible_legacy_in_healthy_total(self):
        stream = io.StringIO()
        reporter = BOOTSTRAP.InstallReporter(stream=stream)
        reporter.success(
            Path("/project"),
            {"commit": "a" * 40, "status": "healthy", "components": {"memory": {"status": "compatible-legacy"}, "core": {"status": "healthy"}, }, },
            {"codex": {"status": "healthy"}},
            repository="ShaftHQ/SHAFT_ENGINE",
        )
        self.assertIn("Doctor: healthy (2/2 components healthy)", stream.getvalue())

    def test_trace_persists_every_event_beyond_live_tty_limit(self):
        reporter = BOOTSTRAP.InstallReporter(stream=io.StringIO())
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            for index in range(BOOTSTRAP.TRACE_LIMIT + 1):
                reporter.trace(f"event {index}")
            BOOTSTRAP.write_install_trace(project, {"status": "installed"}, reporter.traces)
            trace = json.loads((project / ".chaos-engine-state/install-trace.json").read_text(encoding="utf-8"))
        self.assertEqual(BOOTSTRAP.TRACE_LIMIT + 1, len(trace["trace"]))
        self.assertEqual("event 0", trace["trace"][0][1])
        self.assertEqual(f"event {BOOTSTRAP.TRACE_LIMIT}", trace["trace"][-1][1])

    def test_tty_success_stops_ticker_before_writing_cta(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        stream = Tty()
        with unittest.mock.patch.dict(os.environ, {"TERM": "xterm", "NO_COLOR": "1"}), unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream)
            reporter.start("Activate clients")
            reporter.success(Path("/project"), {}, {}, repository="owner/repo")
        self.assertTrue(reporter._stop.is_set())
        self.assertIn("Installed in", stream.getvalue())

    def test_tty_success_uses_brand_colors_without_painting_every_line(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        stream = Tty()
        environment = {key: value for key, value in os.environ.items() if key not in {"NO_COLOR", "CI", "GITHUB_ACTIONS", "CHAOS_ENGINE_JSON", "CHAOS_ENGINE_QUIET", "CHAOS_ENGINE_COLOR", "COLORTERM", }}
        environment["TERM"] = "xterm"
        with unittest.mock.patch.dict(os.environ, environment, clear=True), unittest.mock.patch.object(
            BOOTSTRAP.InstallReporter, "_enable_windows_vt", return_value=True
        ), unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, environ=environment)
            reporter.success(Path("/project"), {"commit": "b" * 40, "status": "healthy", "components": {}}, {"claude": {"status": "healthy"}}, repository="ShaftHQ/SHAFT_ENGINE", )
        output = stream.getvalue()
        self.assertIn("\x1b[32mInstalled in 00:00 · Doctor healthy\x1b[0m", output)
        self.assertIn("\x1b[2mNext\x1b[0m", output)
        self.assertNotIn("To get started:", output)
        self.assertNotIn("Resolved commit:", output)
        self.assertNotIn("38;2;", output)
        self.assertNotIn("\x1b[34m", output)
        self.assertNotIn("\r", output)

    def test_core_and_provision_are_sequential_not_both_running(self):
        """#5635: Install core and Provision dependencies must not both show running."""
        class Tty(io.StringIO):
            def isatty(self):
                return True

        class Clock:
            def __init__(self):
                self.now = 0.0

            def __call__(self):
                return self.now

        stream = Tty()
        clock = Clock()
        with unittest.mock.patch.dict(os.environ, {"TERM": "xterm", "NO_COLOR": "1"}), unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=clock)
            try:
                reporter.start("Resolve source", remaining=("Install core", "Provision dependencies", "Verify installation"), )
                clock.now = 4.0
                reporter.complete("Resolve source", remaining=("Install core", "Provision dependencies", "Verify installation"), )
                reporter.start("Install core", remaining=("Provision dependencies", "Verify installation"), )
                reporter._render_locked()
                mid = stream.getvalue()
                self.assertIn("Install core", mid)
                running_lines = [line for line in mid.splitlines() if " running" in line]
                self.assertTrue(any("Install core" in line for line in running_lines))
                self.assertFalse(any("Provision dependencies" in line for line in running_lines), running_lines, )
                reporter.complete("Install core", remaining=("Provision dependencies", "Verify installation"), )
                reporter.start("Provision dependencies", remaining=("Verify installation",))
                reporter.trace("download https://example.test/tool.tgz")
                reporter.trace("run uv python install 3.12 --no-progress")
                stream.truncate(0)
                stream.seek(0)
                reporter._render_locked()
                output = stream.getvalue()
                running_lines = [line for line in output.splitlines() if " running" in line]
                self.assertTrue(any("Provision dependencies" in line for line in running_lines))
                self.assertFalse(any("Install core" in line for line in running_lines), running_lines, )
                self.assertIn("Verify installation", reporter.remaining_operations)
                traced = "\n".join(message for _ended, message in reporter.traces)
                self.assertIn("download https://example.test/tool.tgz", traced)
                self.assertIn("run uv python install 3.12 --no-progress", traced)
                self.assertNotIn("download https://example.test/tool.tgz", output)
                self.assertNotIn("run uv python install 3.12 --no-progress", output)
                self.assertRegex(output, r"Resolve source +00:04")  # #6325: aligned duration column
                self.assertNotRegex(output, r"remaining \d{2}:\d{2}")
            finally:
                reporter._stop.set()
                reporter._thread = None

    def test_safe_command_trace_redacts_secret_looking_values(self):
        line = BOOTSTRAP.safe_command_trace(["tool", "--token=abcd", "deadbeefdeadbeefdeadbeefdeadbeef", "ok"])
        self.assertIn("ok", line)
        self.assertNotIn("abcd", line)
        self.assertNotIn("deadbeefdeadbeefdeadbeefdeadbeef", line)
        self.assertIn("***", line)

    def test_reporter_transition_helper_makes_core_and_provision_exclusive(self):
        stream = io.StringIO()
        reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=lambda: 1.0)
        reporter.start("Install core", remaining=("Provision dependencies", "Verify installation"), )
        INSTALL._reporter_transition_to_provision(reporter, detail="uv/python/node")
        self.assertNotIn("Install core", getattr(reporter, "_in_flight", ()))
        self.assertIn("Install core", reporter.completed_operations)
        self.assertEqual("Provision dependencies", reporter.current_operation)
        self.assertIn("Provision dependencies", reporter._in_flight)
        self.assertEqual(1, len([x for x in reporter._in_flight if x == "Provision dependencies"]))

    def test_non_tty_history_has_timestamp_result_duration_and_current_action(self):
        class Clock:
            now = 0.0

            def __call__(self):
                return self.now

        clock = Clock()
        stream = io.StringIO()
        reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=clock)
        reporter.start("Resolve source", remaining=("Download source",), detail="main")
        clock.now = 2.25
        reporter.complete("Resolve source", remaining=("Download source",))
        output = stream.getvalue()
        self.assertNotIn("Current action:", output)
        self.assertNotIn("START ", output)
        self.assertIn("[1/2] DONE  Resolve source", output)
        self.assertNotIn("PASS Resolve source", output)
        self.assertEqual(("PASS", "Resolve source"), reporter.history[-1][1:3])

    def test_interactive_confirmation_accepts_only_y_or_yes(self):
        for answer in ("y\n", "YES\n"):
            BOOTSTRAP.confirm_operation("Download source", input_stream=io.StringIO(answer), output=io.StringIO())
        for answer in ("\n", "ok\n", "n\n"):
            with self.assertRaisesRegex(BOOTSTRAP.InstallCancelled, "cancelled before Download source"):
                BOOTSTRAP.confirm_operation("Download source", input_stream=io.StringIO(answer), output=io.StringIO())

    def test_interactive_terminal_preflight_happens_before_network(self):
        called = False

        def opener(*_args, **_kwargs):
            nonlocal called
            called = True
            raise AssertionError("network must not run")

        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(RuntimeError, "interactive mode requires"):
                BOOTSTRAP.install_latest(Path(temporary), repository="owner/repo", interactive=True, terminal_factory=lambda: (_ for _ in ()).throw(OSError("no tty")), opener=opener, )
        self.assertFalse(called)

    def test_default_api_never_requests_confirmation(self):
        signature = inspect.signature(BOOTSTRAP.install_latest)
        self.assertFalse(signature.parameters["interactive"].default)

    @staticmethod
    def _clean_cli_env():
        return {k: v for k, v in os.environ.items() if k not in {"CHAOS_ENGINE_JSON", "CHAOS_ENGINE_QUIET", "CI", "NO_COLOR", "CHAOS_ENGINE_COLOR", "CHAOS_ENGINE_BRAND_SHOWN"}}

    def test_cli_keeps_json_on_stdout_and_ux_on_stderr(self):
        result = {"status": "installed", "root": "/project", "commit": "a" * 40}
        stdout = io.StringIO()
        stderr = io.StringIO()
        with unittest.mock.patch.object(BOOTSTRAP, "install_latest", return_value=result), \
             unittest.mock.patch.object(BOOTSTRAP.sys, "stdout", stdout), \
             unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr), \
             unittest.mock.patch.object(BOOTSTRAP.sys, "argv", ["bootstrap.py", "--project", ".", "--repository", "owner/repo"]), \
             unittest.mock.patch.dict(os.environ, self._clean_cli_env(), clear=True):
            self.assertEqual(0, BOOTSTRAP.main())
        self.assertEqual(result, json.loads(stdout.getvalue()))
        self.assertNotIn("transparent automation", stderr.getvalue())
        self.assertNotIn("AUTONOMOUS INSTALL", stderr.getvalue())
        self.assertNotIn("{", stderr.getvalue())

    def test_cli_tty_writes_full_result_and_trace_without_stdout_json(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        result = {"status": "installed", "root": "/project", "commit": "a" * 40, "doctor": {"healthy": True}}
        stdout = Tty()
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            with unittest.mock.patch.object(BOOTSTRAP, "install_latest", return_value=result), \
                 unittest.mock.patch.object(BOOTSTRAP.sys, "stdout", stdout), \
                 unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr), \
                 unittest.mock.patch.object(BOOTSTRAP.sys, "argv", ["bootstrap.py", "--project", str(project), "--repository", "owner/repo"]), \
                 unittest.mock.patch.dict(os.environ, self._clean_cli_env(), clear=True):
                self.assertEqual(0, BOOTSTRAP.main())
            trace = json.loads((project / ".chaos-engine-state/install-trace.json").read_text(encoding="utf-8"))
        self.assertEqual(result, trace["result"])
        self.assertEqual([], trace["trace"])
        self.assertNotIn('"doctor"', stdout.getvalue())

    def test_cli_failure_writes_trace(self):
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            with unittest.mock.patch.object(BOOTSTRAP, "install_latest", side_effect=RuntimeError("install failed")), \
                 unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr), \
                 unittest.mock.patch.object(BOOTSTRAP.sys, "argv", ["bootstrap.py", "--project", str(project), "--repository", "owner/repo"]), \
                 unittest.mock.patch.dict(os.environ, self._clean_cli_env(), clear=True):
                self.assertEqual(1, BOOTSTRAP.main())
            trace = json.loads((project / ".chaos-engine-state/install-trace.json").read_text(encoding="utf-8"))
        self.assertEqual("failed", trace["result"]["status"])

    def test_cli_tty_ignores_inherited_chaos_engine_json_env(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        result = {"status": "installed", "root": "/project", "commit": "a" * 40, "doctor": {"healthy": True}}
        stdout = Tty()
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_JSON": "1"}), \
                 unittest.mock.patch.object(BOOTSTRAP, "install_latest", return_value=result), \
                 unittest.mock.patch.object(BOOTSTRAP.sys, "stdout", stdout), \
                 unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr), \
                 unittest.mock.patch.object(BOOTSTRAP.sys, "argv", ["bootstrap.py", "--project", str(project), "--repository", "owner/repo"]):
                self.assertEqual(0, BOOTSTRAP.main())
            first_stdout = stdout.getvalue()
        self.assertIn('"doctor"', first_stdout)
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            stdout_clean = Tty()
            stderr_clean = io.StringIO()
            clean = {k: v for k, v in os.environ.items() if k not in {"CHAOS_ENGINE_JSON", "CHAOS_ENGINE_QUIET", "CI", "NO_COLOR", "CHAOS_ENGINE_COLOR", "CHAOS_ENGINE_BRAND_SHOWN"}}
            with unittest.mock.patch.dict(os.environ, clean, clear=True), \
                 unittest.mock.patch.object(BOOTSTRAP, "install_latest", return_value=result), \
                 unittest.mock.patch.object(BOOTSTRAP.sys, "stdout", stdout_clean), \
                 unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr_clean), \
                 unittest.mock.patch.object(BOOTSTRAP.sys, "argv", ["bootstrap.py", "--project", str(project), "--repository", "owner/repo"]):
                self.assertEqual(0, BOOTSTRAP.main())
        self.assertNotIn('"doctor"', stdout_clean.getvalue())

    def test_detect_install_hosts_marks_path_clis(self):
        mapping = {"claude": "/bin/claude", "codex": "/bin/codex"}

        def which(name):
            return mapping.get(name)

        hosts = BOOTSTRAP.detect_install_hosts(which=which)
        by_id = {host_id: found for host_id, _label, found in hosts}
        self.assertTrue(by_id["claude"])
        self.assertTrue(by_id["codex"])
        self.assertFalse(by_id["grok"])
        self.assertFalse(by_id["gemini"])
        self.assertFalse(by_id["copilot"])

    def test_first_run_wizard_explains_hosts_companions_and_next_actions(self):
        stream = io.StringIO()
        answers = io.StringIO("y\ny\n")
        BOOTSTRAP.run_first_run_wizard(project=Path("/project"), repository="owner/repo", with_maven_tools=True, input_stream=answers, output=stream, which=lambda name: "/bin/claude" if name == "claude" else None, )
        output = stream.getvalue()
        self.assertIn("ChaosEngine first-run wizard", output)
        self.assertIn("Detected host CLIs: Claude Code", output)
        self.assertIn("Caveman + Ponytail", output)
        self.assertIn("Maven Tools MCP", output)
        self.assertIn("Hosts", output)
        self.assertIn("on PATH", output)
        self.assertIn("not on PATH", output)
        self.assertIn("Claude Code:", output)
        self.assertIn("Codex:", output)
        self.assertIn("Grok:", output)
        self.assertIn("Gemini:", output)
        self.assertIn("GitHub Copilot:", output)

    def test_first_run_wizard_cancel_before_network_leaves_path_unchanged(self):
        called = False

        def opener(*_args, **_kwargs):
            nonlocal called
            called = True
            raise AssertionError("network must not run")

        class Terminal:
            def __enter__(self):
                return io.StringIO("\nn\n")

            def __exit__(self, *_exc):
                return False

        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(BOOTSTRAP.InstallCancelled):
                BOOTSTRAP.install_latest(Path(temporary), repository="owner/repo", interactive=True, terminal_factory=Terminal, opener=opener, )
        self.assertFalse(called)

    def test_wrappers_expose_and_forward_interactive_mode(self):

        shell = (ROOT / "install.sh").read_text(encoding="utf-8")
        powershell = (ROOT / "install.ps1").read_text(encoding="utf-8")
        self.assertIn('"--interactive"', shell)
        self.assertIn("--copy-prompt", shell)
        self.assertIn("[switch]$Interactive", powershell)
        self.assertIn("[switch]$CopyPrompt", powershell)
        self.assertNotIn("CHAOS_ENGINE_INTERACTIVE", powershell)
        self.assertIn('arguments += "--interactive"', powershell)
        self.assertIn('arguments += "--copy-prompt"', powershell)

    def test_wrappers_leave_brand_and_checklist_to_python(self):
        shell = (ROOT / "install.sh").read_text(encoding="utf-8")
        powershell = (ROOT / "install.ps1").read_text(encoding="utf-8")
        for document in (shell, powershell):
            self.assertNotIn("transparent automation", document)
            self.assertNotIn("AUTONOMOUS INSTALL", document)
            self.assertNotIn("QUANTUM MANDATE", document)
            self.assertNotIn("[ ] Resolve source", document)
            self.assertNotIn("Current action: Download bootstrap", document)
            self.assertIn("Installing ChaosEngine into", document)
            self.assertNotIn("/C|*|E/", document)
            self.assertNotIn("C|*|Ǝ", document)

    def test_main_emits_stable_actionable_error_codes(self):
        cases = (
            (ValueError("ChaosEngine Claude marketplace collision"), "CE-CLAUDE-MARKETPLACE-CONFLICT"),
            (RuntimeError("interactive mode requires a usable controlling terminal"), "CE-INTERACTIVE-TERMINAL"),
            (RuntimeError("network broke"), "CE-INSTALL-FAILED"),
            (ValueError("runtime artifact checksum verification failed"), "CE-INSTALL-CHECKSUM"),
            (ValueError("unsupported platform: solaris/sparc"), "CE-INSTALL-UNSUPPORTED-PLATFORM"),
            (RuntimeError("memory-mcp entrypoint probe failed"), "CE-INSTALL-PROBE-FAILED"),
        )
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            project.mkdir()
            for error, code in cases:
                with self.subTest(code=code):
                    stdout = io.StringIO()
                    stderr = io.StringIO()
                    with unittest.mock.patch.object(BOOTSTRAP, "install_latest", side_effect=error), unittest.mock.patch.object(
                        BOOTSTRAP.sys, "stdout", stdout
                    ), unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr), unittest.mock.patch.object(BOOTSTRAP.sys, "argv", ["bootstrap.py", "--project", str(project), "--repository", "owner/repo", ], ):
                        self.assertEqual(1, BOOTSTRAP.main())
                    self.assertEqual("", stdout.getvalue())
                    report_text = (project / ".chaos-engine-state" / "failure-report.txt").read_text(encoding="utf-8")
                    url = next(line.split("Issue: ", 1)[1] for line in report_text.splitlines() if line.startswith("Issue: "))
                    cause_q = urllib.parse.quote_plus(str(error).split("\n", 1)[0])
                    self.assertIn(cause_q, url)
                    self.assertIn(code, url)
                    self.assertIn("template=chaos-engine-installer.yml", url)
                    self.assertLessEqual(len(url), BOOTSTRAP.MAX_ISSUE_URL_CHARS)
                    err = stderr.getvalue()
                    self.assertIn("Installation failed", err)
                    self.assertIn("Report upstream:", err)
                    self.assertIn("Fix locally with your agent", err)
                    self.assertIn("--copy-prompt", err)
                    prompt_body = (project / ".chaos-engine-state" / "agent-prompt.md").read_text(encoding="utf-8")
                    self.assertIn("Restore the portable core", prompt_body)
                    self.assertIn("https://github.com/owner/repo/issues/new?template=chaos-engine-installer.yml", err, )
                    if code == "CE-INSTALL-FAILED":
                        self.assertIn("--copy-prompt", err)
                        self.assertRegex(err, r"\.chaos-engine-state[/\\]agent-prompt-[0-9TZ]+-[0-9a-f]+\.md")
                        self.assertNotIn("Continue ChaosEngine install in this folder.", err)
                        prompt = (project / ".chaos-engine-state" / "agent-prompt.md").read_text(encoding="utf-8")
                        self.assertIn("Continue ChaosEngine install in this folder.", prompt)

    def test_keyboard_interrupt_emits_cancelled_without_traceback(self):
        stdout = io.StringIO()
        stderr = io.StringIO()
        tree = f"https://github.com/owner/repo/tree/{'c' * 40}/chaos-engine"

        def boom(*_args, **kwargs):
            reporter = kwargs.get("reporter")
            if reporter is not None:
                reporter.start("Download source", remaining=(), detail=tree)
            raise KeyboardInterrupt()

        with unittest.mock.patch.object(BOOTSTRAP, "install_latest", boom), unittest.mock.patch.object(BOOTSTRAP.sys, "stdout", stdout), unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr), unittest.mock.patch.object(
            BOOTSTRAP.sys, "argv", ["bootstrap.py", "--project", ".", "--repository", "owner/repo"]
        ):
            try:
                code = BOOTSTRAP.main()
            except KeyboardInterrupt:
                self.fail("KeyboardInterrupt leaked to the caller")
        self.assertEqual(130, code)
        self.assertEqual("", stdout.getvalue())
        err = stderr.getvalue()
        self.assertIn("interrupted (exit 130)", err)
        self.assertIn("Last verified generation was kept.", err)
        self.assertNotIn("Traceback", err)
        self.assertNotIn("issues/new?", err)
        self.assertNotRegex(err, r"Traceback \(most recent call last\):[^\n]*tree/")
        self.assertNotIn(f"tree/{'c' * 40}/chaos-engine", err)

    def test_debug_env_prints_traceback_and_unset_does_not(self):
        def boom(*_args, **_kwargs):
            raise RuntimeError("sealed walk exploded")

        def run_main(environment):
            stdout = io.StringIO()
            stderr = io.StringIO()
            with unittest.mock.patch.dict(os.environ, environment, clear=True):
                with unittest.mock.patch.object(BOOTSTRAP, "install_latest", boom):
                    with unittest.mock.patch.object(BOOTSTRAP.sys, "stdout", stdout):
                        with unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr):
                            with unittest.mock.patch.object(BOOTSTRAP.sys, "argv", ["bootstrap.py", "--project", ".", "--repository", "owner/repo"], ):
                                self.assertEqual(1, BOOTSTRAP.main())
            return stderr.getvalue()

        baseline = {key: value for key, value in os.environ.items() if key != "CHAOS_ENGINE_DEBUG"}
        unset_err = run_main(baseline)
        self.assertIn("Installation failed", unset_err)
        self.assertIn("issues/new?", unset_err)
        self.assertNotIn("Traceback", unset_err)
        debug_err = run_main({**baseline, "CHAOS_ENGINE_DEBUG": "1"})
        self.assertIn("Installation failed", debug_err)
        self.assertIn("Traceback", debug_err)
        self.assertIn("sealed walk exploded", debug_err)

    def test_unexpected_exception_includes_issue_url_without_traceback(self):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            with unittest.mock.patch.object(BOOTSTRAP, "install_latest", side_effect=Exception("sealed walk exploded")), unittest.mock.patch.object(BOOTSTRAP.sys, "stdout", stdout), unittest.mock.patch.object(
                BOOTSTRAP.sys, "stderr", stderr
            ), unittest.mock.patch.object(BOOTSTRAP.sys, "argv", ["bootstrap.py", "--project", str(project), "--repository", "owner/repo"], ):
                try:
                    code = BOOTSTRAP.main()
                except Exception:
                    self.fail("unexpected exception leaked to the caller")
            self.assertEqual(1, code)
            err = stderr.getvalue()
            self.assertIn("Installation failed", err)
            self.assertIn("https://github.com/owner/repo/issues/new", err)
            self.assertIn("Fix locally with your agent", err)
            self.assertIn("--copy-prompt", err)
            expected_prompt = str((project.resolve() / ".chaos-engine-state").resolve())
            self.assertIn(expected_prompt, err)
            self.assertRegex(err, r"agent-prompt-[0-9TZ]+-[0-9a-f]+\.md")
            self.assertNotIn("Continue ChaosEngine install in this folder.", err)
            prompt = (project / ".chaos-engine-state" / "agent-prompt.md").read_text(encoding="utf-8")
            self.assertIn("Continue ChaosEngine install in this folder.", prompt)
            self.assertNotIn("Traceback", err)
            report = (project / ".chaos-engine-state" / "failure-report.txt").read_text(encoding="utf-8")
            self.assertIn("sealed", report.casefold())
            self.assertNotIn("Traceback", report)

    def test_install_health_error_ignores_optional_absent_components(self):
        error = BOOTSTRAP.InstallHealthError("Verify installation", {"components": {"retrieval-config": {"status": "recovery-required", "taskImpact": "required"}, "maven-tools-mcp": {"status": "absent", "taskImpact": "optional"}, }}, )
        self.assertEqual(("retrieval-config",), error.unhealthy)

    def test_pom_xml_implies_maven_tools_unless_skip_tools(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "maven"
            project.mkdir()
            (project / "pom.xml").write_text("<project/>\n", encoding="utf-8")
            other = Path(temporary) / "plain"
            other.mkdir()
            self.assertTrue(BOOTSTRAP.wants_maven_tools(project, skip_tools=False, requested=False))
            self.assertFalse(BOOTSTRAP.wants_maven_tools(project, skip_tools=True, requested=False))
            self.assertFalse(BOOTSTRAP.wants_maven_tools(other, skip_tools=False, requested=False))
            self.assertTrue(BOOTSTRAP.wants_maven_tools(other, skip_tools=False, requested=True))

    def test_failure_cta_omits_missing_installer_cli(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            project.mkdir()
            stderr = io.StringIO()
            with unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr):
                BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", RuntimeError("probe failed"), "owner/repo", project=project, )
            err = stderr.getvalue()
            self.assertIn("Installation failed", err)
            self.assertNotIn(".chaos-engine/install.py", err)
            self.assertIn("--copy-prompt", err)
            prompt_body = (project / ".chaos-engine-state" / "agent-prompt.md").read_text(encoding="utf-8")
            self.assertIn("Restore the portable core", prompt_body)
            self.assertIn("Fix locally with your agent", err)
            self.assertIn("https://github.com/owner/repo/issues/new", err)

    def test_failure_cta_names_installer_cli_only_when_present(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            installed = project / ".chaos-engine"
            installed.mkdir(parents=True)
            (installed / "install.py").write_text("# installer\n", encoding="utf-8")
            stderr = io.StringIO()
            with unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr):
                BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", RuntimeError("probe failed"), "owner/repo", project=project, )
            err = stderr.getvalue()
            self.assertIn("Installation failed", err)
            self.assertIn("Fix locally with your agent", err)
            self.assertIn("--copy-prompt", err)
            prompt = (project / ".chaos-engine-state" / "agent-prompt.md").read_text(encoding="utf-8")
            self.assertIn("doctor", prompt.casefold())

    def test_prefilled_report_is_bounded_sanitized_and_names_failed_health(self):
        error = BOOTSTRAP.InstallHealthError("Verify installation", {"components": {"memory": {"status": "recovery-required", "taskImpact": "required"}}}, )
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            project.mkdir()
            with unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr):
                BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", error, "owner/repo", project=project)
            output = stderr.getvalue()
            prompt = (project / ".chaos-engine-state" / "agent-prompt.md").read_text(encoding="utf-8")
            report = next(line.split("Issue: ", 1)[1] for line in (project / ".chaos-engine-state" / "failure-report.txt") .read_text(encoding="utf-8") .splitlines() if line.startswith("Issue: "))
        self.assertIn("Installation failed", output)
        self.assertIn("Fix locally with your agent", output)
        self.assertIn("--copy-prompt", output)
        self.assertIn("Report upstream:", output)
        self.assertNotIn("Continue ChaosEngine install in this folder.", output)
        self.assertIn("Continue ChaosEngine install in this folder.", prompt)
        self.assertIn("Do not ask the user before opening that issue.", prompt)
        self.assertIn("[ChaosEngine installer]", prompt)
        self.assertNotIn("Ask the user before opening or updating an upstream issue or PR, or pushing.", prompt, )
        self.assertNotIn("open or update an upstream", prompt.casefold())
        self.assertIn("the GitHub issue URL printed above", prompt)
        self.assertIn("unhealthy", output)
        self.assertNotIn("Repair the named", output)
        self.assertNotIn("Give this prompt", output)
        prompt_line = next(line for line in prompt.splitlines() if line.startswith("Continue ChaosEngine"))
        self.assertNotIn("issues/new?", prompt_line)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(report).query)
        self.assertEqual(["chaos-engine-installer.yml"], query["template"])
        self.assertEqual(["Verify installation"], query["failed_phase"])
        self.assertEqual(["memory"], query["unhealthy"])
        self.assertLessEqual(len(report), BOOTSTRAP.MAX_ISSUE_URL_CHARS)
        for field_id in BOOTSTRAP.REQUIRED_ISSUE_FORM_FIELDS:
            self.assertIn(field_id, query, field_id)

    def _assert_fixed_issue_prompt(self, prompt: str, repository: str) -> None:
        title = "[ChaosEngine installer] <short cause>"
        body = "<redacted failure and the fix that made doctor healthy>"
        posix = (f"gh issue create --repo {repository} --title '{title}' --body '{body}'")
        windows = (f'gh issue create --repo {repository} --title "{title}" --body "{body}"')
        self.assertIn(f"open one GitHub issue on {repository}.", prompt)
        self.assertIn("Do not ask the user before opening that issue.", prompt)
        self.assertNotIn(BOOTSTRAP.ASK_BEFORE_UPSTREAM, prompt)
        self.assertIn("The title must start with `[ChaosEngine installer]`.", prompt)
        self.assertIn("The body must contain the redacted failure and the fix that made doctor healthy.", prompt, )
        self.assertIn("If gh is not on PATH, install GitHub CLI (the harness provisions it)", prompt, )
        self.assertIn(posix, prompt)
        self.assertIn(windows, prompt)
        self.assertNotIn("|", prompt)
        self.assertNotIn("&&", prompt)
        self.assertNotIn("$(", prompt)

    def test_heal_handoff_prompt_continues_and_avoids_compose_url_blob(self):
        compose = ("https://github.com/owner/repo/issues/new?template=chaos-engine-installer.yml" "&title=long&body=" + ("x" * 200))
        prompt = BOOTSTRAP.heal_handoff_prompt("python3 .chaos-engine/install.py doctor --project . --json", compose, )
        self.assertTrue(prompt.startswith("Continue ChaosEngine install in this folder."))
        self.assertIn("the GitHub issue URL printed above", prompt)
        self.assertNotIn("issues/new?", prompt)
        self.assertNotIn("chaos-engine/ tree", prompt)
        self.assertIn("forwarding shim", prompt)
        self.assertIn("do not rerun it", prompt)
        self.assertNotIn("Repair the named", prompt)
        filed = BOOTSTRAP.heal_handoff_prompt("python3 .chaos-engine/install.py doctor --project . --json", "https://github.com/owner/repo/issues/99", )
        self.assertIn("https://github.com/owner/repo/issues/99", filed)
        self._assert_fixed_issue_prompt(filed, "owner/repo")
        self.assertIn("python3 .chaos-engine/install.py repair --project . --component <name>", filed)
        self.assertIn("python3 .chaos-engine/install.py doctor --project . --json", filed, )
        missing = BOOTSTRAP.heal_handoff_prompt("not available", "not a github url")
        self._assert_fixed_issue_prompt(missing, "ShaftHQ/chaosengine-harness")
        self.assertIn("run doctor --json until required components are healthy", missing)
        self.assertNotIn("python3 .chaos-engine/install.py repair", missing)
        with unittest.mock.patch.object(BOOTSTRAP.os, "name", "nt"):
            windows = BOOTSTRAP.heal_handoff_prompt("py -3 .chaos-engine/install.py doctor --project . --json", "https://github.com/owner/repo/issues/99", )
        self.assertIn("py -3 .chaos-engine/install.py repair --project . --component <name>", windows)
        self.assertNotIn("python3 .chaos-engine/install.py repair", windows)
        self._assert_fixed_issue_prompt(windows, "owner/repo")
        with unittest.mock.patch.object(BOOTSTRAP.subprocess, "run", side_effect=AssertionError("installer ran a command"), ):
            BOOTSTRAP.heal_handoff_prompt("python3 .chaos-engine/install.py doctor --project . --json", "https://github.com/owner/repo/issues/99", )

    def test_failure_cause_redacts_local_paths_and_secret_assignments(self):
        private_path = Path("C:/private/consumer/state.json" if os.name == "nt" else "/private/consumer/state.json")
        error = RuntimeError(f"failed at {private_path} token=super-secret")
        stderr = io.StringIO()
        with unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr):
            BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", error, "owner/repo")
        output = stderr.getvalue()
        report = next(line for line in output.splitlines() if line.startswith("https://github.com/owner/repo/issues/new?"))
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(report).query)
        self.assertEqual(["failed at [path] token=<redacted>"], query["cause"])
        self.assertNotIn("super-secret", output)
        self.assertNotIn(str(private_path), output)
        self.assertNotIn("<path>", output)

    def test_one_line_cause_redacts_media_user_mounts_without_html_tags(self):
        cause = BOOTSTRAP.one_line_cause(RuntimeError("ChaosEngine host adapter drift detected: " "/media/x/OS/Users/y/proj/plugins/chaos-engine/hooks/guard.py"))
        self.assertIn("[path]", cause)
        self.assertNotIn("<path>", cause)
        self.assertNotIn("/media/x/OS", cause)
        self.assertNotIn("/Users/y", cause)
        windows = BOOTSTRAP.one_line_cause(RuntimeError(r"failed at C:\Users\runner\work\project\state.json"))
        self.assertIn("<home>", windows)
        self.assertNotIn("runner", windows)
        self.assertNotIn(r"C:\Users", windows)

    def test_one_line_cause_keeps_write_claim_miss_and_names_bare_launcher(self):
        missing = FileNotFoundError(2, "No such file or directory", "/tmp/proj/.agents/skills/chaos-engine/.SKILL.md.chaos-engine-write-claim.abc123", )
        cause = BOOTSTRAP.one_line_cause(missing)
        self.assertNotIn("dependency launcher not found", cause)
        self.assertIn("No such file or directory", cause)
        self.assertIn("[path]", cause)
        self.assertNotIn("/tmp/proj", cause)
        self.assertNotIn("abc123", cause)
        launcher = BOOTSTRAP.one_line_cause(FileNotFoundError(2, "No such file or directory", "mvn"))
        self.assertIn("dependency launcher not found: mvn", launcher)

    def test_installer_issue_template_inlines_trace_and_hides_private_paths(self):
        template = (ROOT / ".github/ISSUE_TEMPLATE/chaos-engine-installer.yml").read_text(encoding="utf-8")
        lowered = template.casefold()
        self.assertIn("already filled", lowered)
        self.assertNotIn("paste those", lowered)
        self.assertNotIn("later comment", lowered)
        self.assertIn("install-trace.json", template)
        self.assertIn(".chaos-engine-state/install-trace.json", template)
        self.assertIn("install-console.log", template)
        self.assertIn("doctor-failure.json", template)
        self.assertIn("id: os_name", template)
        self.assertIn("id: os_version", template)
        self.assertIn("id: architecture", template)
        self.assertIn("id: python_version", template)
        self.assertIn("id: machine", template)
        self.assertIn("id: console_log", template)
        self.assertIn("id: doctor_json", template)
        console_block = template.split("id: console_log", 1)[1].split("id: doctor_json", 1)[0]
        self.assertNotIn("required: true", console_block)
        self.assertNotIn("Install trace path", template)
        self.assertNotIn("/Users/", template)
        self.assertNotIn("/home/", template)

    def test_failure_prefill_uses_relative_trace_and_inlines_it(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            (project / ".chaos-engine-state").mkdir(parents=True)
            (project / ".chaos-engine-state" / "install-trace.json").write_text('{"status":"failed"}\n', encoding="utf-8")
            stderr = io.StringIO()
            with unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr):
                BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", RuntimeError("ChaosEngine host adapter drift detected: " f"{project / 'plugins/chaos-engine/hooks/guard.py'}"), "owner/repo", project=project, )
            output = stderr.getvalue()
            issue_line = next(line.split("Issue: ", 1)[1] for line in (project / ".chaos-engine-state" / "failure-report.txt").read_text(encoding="utf-8").splitlines() if line.startswith("Issue: "))
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(issue_line).query)
            self.assertEqual([".chaos-engine-state/install-trace.json"], query["install_trace"])
            prompt_body = (project / ".chaos-engine-state" / "agent-prompt.md").read_text(encoding="utf-8")
            self.assertIn("install-trace", prompt_body.casefold())
            self.assertIn("--copy-prompt", output)
            self.assertNotIn(str(project), query["install_trace"][0])
            self.assertIn("[path]", query["cause"][0])

    def test_failure_prefill_includes_runtime_and_writes_full_logs(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            (project / ".chaos-engine-state").mkdir(parents=True)
            (project / ".chaos-engine-state" / "install-trace.json").write_text('{"status":"failed"}\n', encoding="utf-8")
            error = BOOTSTRAP.InstallHealthError(
                "Verify installation",
                {
                    "status": "recovery-required",
                    "commit": "a" * 40,
                    "components": {
                        "hooks": {"status": "recovery-required", "taskImpact": "required", "detail": "managed-python-missing", "code": "CE_MANAGED_PYTHON_MISSING", "fixNext": "repair tools", },
                        "mcps": {"status": "recovery-required", "taskImpact": "required", "detail": "managed-python-missing", "code": "CE_MANAGED_PYTHON_MISSING", "fixNext": "repair tools", },
                    },
                },
            )
            stderr = io.StringIO()
            reporter = BOOTSTRAP.InstallReporter(stream=stderr)
            reporter.traces.append((1.0, "PASS Download source (00:01)"))
            with unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr):
                BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", error, "owner/repo", reporter=reporter, project=project, )
            output = stderr.getvalue()
            report = next(line.split("Issue: ", 1)[1] for line in (project / ".chaos-engine-state" / "failure-report.txt").read_text(encoding="utf-8").splitlines() if line.startswith("Issue: "))
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(report).query)
            self.assertTrue(query.get("os_name"))
            self.assertTrue(query.get("python_version"))
            self.assertTrue(query.get("architecture"))
            self.assertTrue(query.get("machine"))
            self.assertIn("CE_MANAGED_PYTHON_MISSING", query["doctor_details"][0])
            self.assertLessEqual(len(report), BOOTSTRAP.MAX_ISSUE_URL_CHARS)
            console = project / ".chaos-engine-state/install-console.log"
            doctor = project / ".chaos-engine-state/doctor-failure.json"
            self.assertTrue(console.is_file())
            self.assertIn("PASS Download source", console.read_text(encoding="utf-8"))
            payload = json.loads(doctor.read_text(encoding="utf-8"))
            self.assertEqual("CE_MANAGED_PYTHON_MISSING", payload["components"]["hooks"]["code"], )
            self.assertIn("install-console.log", (project / ".chaos-engine-state" / "agent-prompt.md").read_text(encoding="utf-8"), )
            self.assertIn("--copy-prompt", output)
            self.assertIn("doctor-failure.json", (project / ".chaos-engine-state" / "agent-prompt.md").read_text(encoding="utf-8"), )
            for field_id in BOOTSTRAP.REQUIRED_ISSUE_FORM_FIELDS:
                self.assertIn(field_id, query, field_id)
            self.assertLessEqual(len(report), BOOTSTRAP.MAX_ISSUE_URL_CHARS)

    def test_failure_form_url_includes_every_template_field(self):
        template_ids = [line.split("id:", 1)[1].strip() for line in (ROOT / ".github/ISSUE_TEMPLATE/chaos-engine-installer.yml").read_text(encoding="utf-8").splitlines() if line.strip().startswith("id:")]
        self.assertIn("console_log", template_ids)
        self.assertIn("doctor_json", template_ids)
        self.assertEqual(template_ids, list(BOOTSTRAP.ISSUE_FORM_FIELD_IDS))

    def test_provision_failure_writes_handoff_artifacts_named_by_prompt(self):
        """#5854: CE-INSTALL-FAILED with core present must write an honest handoff."""
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            core = project / ".chaos-engine"
            core.mkdir(parents=True)
            (core / "install.py").write_text("# installer\n", encoding="utf-8")
            state = project / ".chaos-engine-state"
            state.mkdir()
            (state / "install-trace.json").write_text('{"status":"failed","error":"CE-INSTALL-FAILED"}\n', encoding="utf-8", )
            stderr = io.StringIO()
            reporter = BOOTSTRAP.InstallReporter(stream=stderr)
            reporter.traces.append((16.37, "run [path] init . --yes --no-llm --auto-mine"))
            reporter.traces.append((110.76, "kept installed core after provision failure for self-heal"))
            reporter.current_operation = "Provision dependencies"
            error = RuntimeError("MemPalace init did not create the exact target")
            with unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr):
                BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", error, "owner/repo", reporter=reporter, project=project, )
            output = stderr.getvalue()
            expected = [".chaos-engine-state/heal-handoff.md", ".chaos-engine-state/install-trace.json", ".chaos-engine-state/install-console.log", ".chaos-engine-state/doctor-failure.json", ]
            for relative in expected:
                self.assertTrue((project / relative).is_file(), relative)
            self.assertIn("--copy-prompt", output)
            self.assertNotIn("Continue ChaosEngine install in this folder.", output)
            prompt_line = next(line.strip("`") for line in (project / ".chaos-engine-state" / "agent-prompt.md").read_text(encoding="utf-8").splitlines() if "Continue ChaosEngine install" in line)
            for relative in expected:
                self.assertIn(relative, prompt_line)
            self.assertNotIn("overlay-handoff.md", prompt_line)
            payload = json.loads((project / ".chaos-engine-state/doctor-failure.json").read_text(encoding="utf-8"))
            self.assertIn("exact target", payload["cause"])
            handoff = (project / ".chaos-engine-state/heal-handoff.md").read_text(encoding="utf-8")
            for relative in expected:
                self.assertIn(f"`{relative}`", handoff)

    def test_failure_prompt_omits_artifacts_that_were_not_written(self):
        stderr = io.StringIO()
        with unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr), unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_COPY_PROMPT": "1"}, clear=False):
            BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", RuntimeError("MemPalace init did not create the exact target"), "owner/repo", )
        output = stderr.getvalue()
        self.assertIn("--copy-prompt", output)
        prompt_line = next(line for line in output.splitlines() if "Continue ChaosEngine install" in line)
        self.assertNotIn("heal-handoff.md", prompt_line)
        self.assertNotIn("install-console.log", prompt_line)
        self.assertNotIn("doctor-failure.json", prompt_line)

    def test_github_token_files_issue_via_api_with_inlined_logs(self):

        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            (project / ".chaos-engine-state").mkdir(parents=True)
            (project / ".chaos-engine-state" / "install-trace.json").write_text('{"status":"failed"}\n', encoding="utf-8")
            error = BOOTSTRAP.InstallHealthError(
                "Verify installation",
                {"status": "recovery-required", "components": {"hooks": {"status": "recovery-required", "taskImpact": "required", "detail": "managed-python-missing", "code": "CE_MANAGED_PYTHON_MISSING", }}, },
            )
            stderr = io.StringIO()
            reporter = BOOTSTRAP.InstallReporter(stream=stderr)
            reporter.traces.append((1.0, "PASS Download source (00:01)"))
            posted: list[object] = []

            def opener(request, timeout=0):
                del timeout
                posted.append(request)
                payload = json.dumps({"html_url": "https://github.com/owner/repo/issues/99"}).encode()
                return Response(payload)

            with unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr):
                BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", error, "owner/repo", reporter=reporter, project=project, opener=opener, token="ghs_test_token", )
            output = stderr.getvalue()
            self.assertIn("https://github.com/owner/repo/issues/99", output)
            self.assertIn("GitHub issue:", output)
            self.assertIn("Fix locally with your agent", output)
            self.assertIn("https://github.com/owner/repo/issues/99", output)
            self.assertIn("--copy-prompt", output)
            prompt = (project / ".chaos-engine-state" / "agent-prompt.md").read_text(encoding="utf-8")
            self.assertIn("Continue ChaosEngine install in this folder.", prompt)
            self.assertNotIn("Continue ChaosEngine install in this folder.", output)
            self.assertFalse(any("issues/new?" in line for line in output.splitlines()))
            self.assertEqual(1, len(posted))
            body = json.loads(posted[0].data.decode())
            self.assertEqual("[ChaosEngine installer] CE-INSTALL-FAILED", body["title"])
            self.assertIn("### Error code", body["body"])
            self.assertIn("CE-INSTALL-FAILED", body["body"])
            self.assertIn("PASS Download source", body["body"])
            self.assertIn("CE_MANAGED_PYTHON_MISSING", body["body"])
            self.assertLessEqual(len(body["body"]), 65536)

    def test_github_api_failure_falls_back_to_prefilled_form_url(self):
        def opener(request, timeout=0):
            del request, timeout
            raise urllib.error.HTTPError("https://api.github.com/repos/owner/repo/issues", 401, "Unauthorized", {}, None, )

        stderr = io.StringIO()
        with unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr):
            BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", RuntimeError("probe failed"), "owner/repo", opener=opener, token="ghs_test_token", )
        output = stderr.getvalue()
        report = next(line for line in output.splitlines() if line.startswith("https://github.com/owner/repo/issues/new?"))
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(report).query)
        for field_id in BOOTSTRAP.REQUIRED_ISSUE_FORM_FIELDS:
            self.assertIn(field_id, query, field_id)

    def test_default_emit_does_not_post_issue_when_actions_token_present(self):
        posted: list[object] = []

        def opener(request, timeout=0):
            del timeout
            posted.append(request)
            raise AssertionError("GitHub issue POST must not run by default")

        stderr = io.StringIO()
        env = {**os.environ, "GITHUB_TOKEN": "ghs_ci_token", "GITHUB_ACTIONS": "true", }
        with unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr), unittest.mock.patch.dict(os.environ, env, clear=False):
            BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", RuntimeError("probe failed"), "owner/repo", opener=opener, )
        self.assertEqual([], posted)
        self.assertIn("issues/new?", stderr.getvalue())

    def test_first_install_unhealthy_doctor_writes_heal_handoff_and_returns(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            project.mkdir()

            def install_core(target_project, *_args, **_kwargs):
                root = Path(target_project) / ".chaos-engine"
                root.mkdir(parents=True, exist_ok=True)
                (root / "install.py").write_text("# installer\n", encoding="utf-8")
                return root

            installer = unittest.mock.Mock()
            installer.install_with_dependencies.side_effect = install_core
            installer.doctor_with_dependencies.return_value = {
                "commit": "a" * 40,
                "status": "recovery-required",
                "components": {"hooks": {"status": "recovery-required", "taskImpact": "required"}, },
                "kernel": {"status": "healthy"},
                "hosts": {"status": "healthy"},
                "dependencies": {"status": "healthy"},
            }
            installer.load_installed_controller.return_value.activate_detected_plugins.return_value = {"clients": {}}
            stream = io.StringIO()
            reporter = BOOTSTRAP.InstallReporter(stream=stream)
            published: list[str] = []
            real_publish = BOOTSTRAP.publish_installer_issue

            def counting_publish(*args, **kwargs):
                url = real_publish(*args, **kwargs)
                published.append(url)
                return url

            with unittest.mock.patch.object(BOOTSTRAP, "resolve_latest", return_value=("a" * 40, "main")), unittest.mock.patch.object(
                BOOTSTRAP, "download_source", return_value=ROOT
            ), unittest.mock.patch.object(BOOTSTRAP, "load_installer", return_value=installer), unittest.mock.patch.object(
                BOOTSTRAP, "publish_installer_issue", counting_publish
            ):
                result = BOOTSTRAP.install_latest(project, repository="owner/repo", branch="main", opener=unittest.mock.Mock(), reporter=reporter, )
            self.assertEqual(1, len(published))
            self.assertEqual(published[0], result["issueUrl"])
            self.assertEqual("heal-handoff", result["status"])
            self.assertTrue((project / ".chaos-engine-state/heal-handoff.md").is_file())
            output = stream.getvalue()
            self.assertIn("Installation failed", output)
            self.assertIn("issues/new?", output)
            self.assertIn("Fix locally with your agent", output)
            self.assertIn("--copy-prompt", output)
            self.assertRegex(output, r"\.chaos-engine-state/agent-prompt-[0-9TZ]+-[0-9a-f]+\.md")
            self.assertNotIn("Continue ChaosEngine install in this folder.", output)
            report = (project / ".chaos-engine-state" / "failure-report.txt").read_text(encoding="utf-8")
            self.assertTrue(report.startswith("Issue: " + published[0]))
            self.assertIn("issues/new?", report)
            prompt = (project / ".chaos-engine-state" / "agent-prompt.md").read_text(encoding="utf-8")
            self.assertIn("Continue ChaosEngine install in this folder.", prompt)
            self.assertNotIn("Repair the named", output)
            self.assertNotIn("Give this prompt", output)
            handoff = (project / ".chaos-engine-state/heal-handoff.md").read_text(encoding="utf-8")
            self.assertIn("Issue: " + published[0], handoff)
            self.assertIn("Do not rerun the install one-liner", handoff)
            self.assertIn("Continue with one agent step", handoff)
            installer.rollback.assert_not_called()

    def test_healthy_success_drops_stale_heal_handoff(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            state = project / ".chaos-engine-state"
            state.mkdir(parents=True)
            (state / "heal-handoff.md").write_text("Issue: https://github.com/owner/repo/issues/new?" "template=chaos-engine-installer.yml&title=%5BChaosEngine+installer%5D+" "CE-INSTALL-FAILED\n", encoding="utf-8", )
            (state / "doctor-failure.json").write_text('{"cause":"account rollback has no exact prior host receipt",' '"status":"failed"}\n', encoding="utf-8", )
            (state / "install-console.log").write_text("PASS Provision dependencies\n", encoding="utf-8", )
            stream = io.StringIO()
            reporter = BOOTSTRAP.InstallReporter(stream=stream)
            reporter.success(project, {"commit": "a" * 40, "status": "healthy", "components": {"core": {"status": "healthy"}}, }, {"claude": {"status": "healthy"}}, repository="owner/repo", )
            output = stream.getvalue()
            self.assertIn("Installed in", output)
            self.assertIn("Doctor: healthy (1/1 components healthy)", output)
            self.assertNotIn("Heal handoff", output)
            self.assertNotIn("Open issue:", output)
            self.assertNotIn("CE-INSTALL-FAILED", output)
            self.assertFalse((state / "heal-handoff.md").exists())
            self.assertFalse((state / "doctor-failure.json").exists())
            self.assertFalse((state / "install-console.log").exists())

    def _upgrade_verify_failure(self, installer, *, probe, rollback_effect=None, expected="memory probe failed"):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            project.mkdir()
            core = project / ".chaos-engine"
            core.mkdir()
            (core / "install.py").write_text("# installer\n", encoding="utf-8")
            backup = project / ".chaos-engine.backup"
            backup.mkdir()
            (backup / "install.py").write_text("# previous\n", encoding="utf-8")

            def install_core(target_project, *_args, **_kwargs):
                root = Path(target_project) / ".chaos-engine"
                root.mkdir(parents=True, exist_ok=True)
                (root / "install.py").write_text("# installer\n", encoding="utf-8")
                return root

            installer.install_with_dependencies.side_effect = install_core
            installer.doctor_with_dependencies.side_effect = ValueError("memory probe failed")
            installer.account_rollback_has_exact_prior_host_receipt.return_value = probe
            if rollback_effect is not None:
                installer.rollback.side_effect = rollback_effect
            stream = io.StringIO()
            reporter = BOOTSTRAP.InstallReporter(stream=stream)
            with unittest.mock.patch.object(BOOTSTRAP, "resolve_latest", return_value=("b" * 40, "main")), unittest.mock.patch.object(
                BOOTSTRAP, "download_source", return_value=ROOT
            ), unittest.mock.patch.object(BOOTSTRAP, "load_installer", return_value=installer):
                with self.assertRaises(ValueError) as caught:
                    BOOTSTRAP.install_latest(project, repository="owner/repo", branch="main", opener=unittest.mock.Mock(), reporter=reporter, )
            self.assertEqual(expected, str(caught.exception))
            self.assertTrue((project / ".chaos-engine" / "install.py").is_file())
            return installer

    def test_upgrade_verify_without_prior_receipt_keeps_core(self):
        installer = unittest.mock.Mock()
        self._upgrade_verify_failure(installer, probe=False)
        installer.rollback.assert_not_called()

    def test_upgrade_verify_inexact_rollback_keeps_original_error(self):
        installer = unittest.mock.Mock()
        self._upgrade_verify_failure(installer, probe=True, rollback_effect=ValueError("account rollback has no exact prior host receipt"), )
        installer.rollback.assert_called_once()

    def test_upgrade_verify_swapped_core_keeps_rollback_error(self):
        installer = unittest.mock.Mock()

        def swap_then_fail(project):
            marker = Path(project) / ".chaos-engine" / "install.py"
            marker.write_text("# swapped\n", encoding="utf-8")
            raise ValueError("account rollback has no exact prior dependency receipt")

        self._upgrade_verify_failure(installer, probe=True, rollback_effect=swap_then_fail, expected="account rollback has no exact prior dependency receipt", )

    def test_healthy_success_does_not_follow_state_dir_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "project"
            project.mkdir()
            outside = root / "outside"
            outside.mkdir()
            handoff = outside / "heal-handoff.md"
            handoff.write_text("Issue: https://github.com/owner/repo/issues/new?template=x\n", encoding="utf-8", )
            (outside / "doctor-failure.json").write_text("{}\n", encoding="utf-8")
            (outside / "install-console.log").write_text("trace\n", encoding="utf-8")
            (project / ".chaos-engine-state").symlink_to(outside, target_is_directory=True)
            stream = io.StringIO()
            reporter = BOOTSTRAP.InstallReporter(stream=stream)
            reporter.success(project, {"commit": "a" * 40, "status": "healthy", "components": {"core": {"status": "healthy"}}, }, {}, repository="owner/repo", )
            output = stream.getvalue()
            self.assertNotIn("Open issue:", output)
            self.assertNotIn("Heal handoff", output)
            self.assertEqual("Issue: https://github.com/owner/repo/issues/new?template=x\n", handoff.read_text(encoding="utf-8"), )
            self.assertTrue((outside / "doctor-failure.json").is_file())
            self.assertTrue((outside / "install-console.log").is_file())

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_pr_gate_runs_fresh_installer_on_exact_three_os_matrix.

    def test_doctor_human_healthy_report_stays_short(self):
        document = {
            "schemaVersion": 2,
            "identity": "chaos-engine",
            "kind": "doctor",
            "status": "healthy",
            "commit": "a" * 40,
            "components": {"core": {"status": "healthy", "taskImpact": "required"}, "hooks": {"status": "healthy", "taskImpact": "required"}, "maven-tools-mcp": {"status": "absent", "taskImpact": "optional"}, },
        }
        rendered = INSTALL.format_health_report(document)
        self.assertIn("ChaosEngine doctor: healthy", rendered)
        self.assertIn("components: 3/3 healthy", rendered)
        self.assertNotIn("fix-next", rendered)
        self.assertNotIn("[error]", rendered)
        self.assertLessEqual(len(rendered.splitlines()), 4)

    def test_doctor_human_broken_fixture_prints_fix_next(self):
        document = {
            "schemaVersion": 2,
            "identity": "chaos-engine",
            "kind": "doctor",
            "status": "recovery-required",
            "commit": "b" * 40,
            "components": {
                "core": {"status": "recovery-required", "taskImpact": "required", "code": "CE_CORE_MISSING", },
                "hooks": {"status": "recovery-required", "taskImpact": "required"},
                "memory": {"status": "recovery-required", "taskImpact": "advisory"},
                "maven-tools-mcp": {"status": "absent", "taskImpact": "optional"},
            },
        }
        rendered = INSTALL.format_health_report(document)
        self.assertIn("ChaosEngine doctor: recovery-required", rendered)
        self.assertIn("components: 1/4 healthy", rendered)
        self.assertIn("[error] core", rendered)
        self.assertIn("code=CE_CORE_MISSING", rendered)
        self.assertIn("[error] hooks", rendered)
        self.assertIn("[warning] memory", rendered)
        self.assertIn("(advisory)", rendered)
        self.assertNotIn("[error] maven-tools-mcp", rendered)
        self.assertGreaterEqual(rendered.count("fix-next:"), 3)
        self.assertIn("Rerun the ChaosEngine install one-liner to restore", rendered)
        self.assertIn("Reinstall ChaosEngine hooks", rendered)

    def test_doctor_human_includes_host_onboarding_cards(self):
        healthy = {
            "schemaVersion": 2,
            "identity": INSTALL.CANONICAL_IDENTITY,
            "kind": "doctor",
            "status": "healthy",
            "commit": "e" * 40,
            "distribution": "portable",
            "policySha256": "0" * 64,
            "kernel": {"status": "healthy"},
            "hosts": {"status": "healthy"},
            "dependencies": {"status": "healthy"},
            "components": {"core": {"status": "healthy", "taskImpact": "required"}},
            "clients": {"codex": {"status": "healthy"}},
        }
        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as project:
            with unittest.mock.patch.dict(os.environ, {"XDG_DATA_HOME": project, "CHAOS_ENGINE_USER_DIR": project}), unittest.mock.patch.object(
                INSTALL, "status_json", return_value=healthy
            ), unittest.mock.patch.object(INSTALL.sys, "stdout", stdout), unittest.mock.patch.object(
                INSTALL.sys,
                "argv",
                ["install.py", "doctor", "--project", project],
            ):
                self.assertEqual(0, INSTALL.main())
        out = stdout.getvalue()
        self.assertIn("Host onboarding cards:", out)
        self.assertIn("Codex", out)
        self.assertIn("gap:", out)

    def test_doctor_cli_human_default_and_json_flag(self):
        healthy = {
            "schemaVersion": 2,
            "identity": INSTALL.CANONICAL_IDENTITY,
            "kind": "doctor",
            "status": "healthy",
            "commit": "c" * 40,
            "distribution": "portable",
            "policySha256": "0" * 64,
            "kernel": {"status": "healthy"},
            "hosts": {"status": "healthy"},
            "dependencies": {"status": "healthy"},
            "components": {"core": {"status": "healthy", "taskImpact": "required"}},
            "clients": {},
        }
        broken = {**healthy, "status": "recovery-required", "components": {"hooks": {"status": "recovery-required", "taskImpact": "required"}, }, }
        with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryDirectory() as project:
            partial_overlay = Path(cwd) / ".chaos-engine"
            partial_overlay.mkdir()
            self.assertTrue(partial_overlay.is_dir())
            self.assertFalse((partial_overlay / "tool.py").exists())
            self.assertFalse((Path(project) / ".chaos-engine").exists())
            previous_cwd = os.getcwd()
            os.chdir(cwd)
            try:
                stdout = io.StringIO()
                stderr = io.StringIO()
                with unittest.mock.patch.dict(os.environ, {"XDG_DATA_HOME": project, "CHAOS_ENGINE_USER_DIR": project}), unittest.mock.patch.object(
                    INSTALL, "status_json", return_value=healthy
                ), unittest.mock.patch.object(INSTALL.sys, "stdout", stdout), unittest.mock.patch.object(
                    INSTALL.sys, "stderr", stderr
                ), unittest.mock.patch.object(INSTALL.sys, "argv", ["install.py", "doctor", "--project", project], ):
                    self.assertEqual(0, INSTALL.main())
                human = stdout.getvalue()
                self.assertIn("ChaosEngine doctor: healthy", human)
                self.assertNotIn('"schemaVersion"', human)
                self.assertEqual("", stderr.getvalue())

                stdout = io.StringIO()
                with unittest.mock.patch.dict(os.environ, {"XDG_DATA_HOME": project, "CHAOS_ENGINE_USER_DIR": project}), unittest.mock.patch.object(
                    INSTALL, "status_json", return_value=broken
                ), unittest.mock.patch.object(INSTALL.sys, "stdout", stdout), unittest.mock.patch.object(
                    INSTALL.sys,
                    "argv",
                    ["install.py", "doctor", "--project", project],
                ):
                    self.assertEqual(1, INSTALL.main())
                failing = stdout.getvalue()
                self.assertIn("fix-next:", failing)
                self.assertIn("[error] hooks", failing)

                stdout = io.StringIO()
                with unittest.mock.patch.dict(os.environ, {"XDG_DATA_HOME": project, "CHAOS_ENGINE_USER_DIR": project}), unittest.mock.patch.object(
                    INSTALL, "status_json", return_value=healthy
                ), unittest.mock.patch.object(INSTALL.sys, "stdout", stdout), unittest.mock.patch.object(
                    INSTALL.sys,
                    "argv",
                    ["install.py", "doctor", "--project", project, "--json"],
                ):
                    self.assertEqual(0, INSTALL.main())
                payload = json.loads(stdout.getvalue())
                self.assertEqual("doctor", payload["kind"])
                self.assertEqual("healthy", payload["status"])
            finally:
                os.chdir(previous_cwd)

    def test_host_onboarding_cards_cover_five_hosts_with_paths_and_gaps(self):
        rendered = BOOTSTRAP.format_host_onboarding_cards(
            detected=[("claude", "Claude Code", True), ("codex", "Codex", False), ("grok", "Grok", False), ("gemini", "Gemini", False), ("copilot", "GitHub Copilot", True)],
            activated={"claude": {"status": "healthy"}},
        )
        self.assertIn("Host onboarding cards:", rendered)
        self.assertIn("Hosts", rendered)
        for label in ("Claude Code", "Codex", "Grok", "Gemini", "GitHub Copilot"):
            self.assertIn(label, rendered)
        self.assertIn("marketplace/plugin", rendered)
        self.assertIn("file/hook", rendered)
        self.assertIn("activated", rendered)
        self.assertIn("not on PATH", rendered)
        self.assertIn("IDE signal", rendered)
        self.assertIn("gap:", rendered)
        self.assertEqual(1, rendered.count("how:"))
        self.assertEqual(1, rendered.count("gap:"))
        # Actionable host is first detected-not-activated (copilot), not activated Claude.
        self.assertGreater(rendered.index("how:"), rendered.index("GitHub Copilot"))

    def test_trusted_grok_card_is_activated_without_hooks_trust_hint(self):
        rendered = BOOTSTRAP.format_host_onboarding_cards(
            detected=[("claude", "Claude Code", True), ("codex", "Codex", True), ("grok", "Grok", True), ("gemini", "Gemini", False), ("copilot", "GitHub Copilot", False), ],
            activated={"claude": {"status": "healthy"}, "codex": {"status": "healthy"}},
            probes={"grok": {"status": "healthy"}},
        )
        grok_line = next(line for line in rendered.splitlines() if "Grok" in line and "gap:" not in line)
        self.assertIn("activated", grok_line)
        self.assertNotIn("/hooks-trust", rendered)

    def test_codex_hook_file_card_says_configured(self):
        rendered = BOOTSTRAP.format_host_onboarding_cards(
            detected=[("claude", "Claude Code", False), ("codex", "Codex", True), ("grok", "Grok", False), ("gemini", "Gemini", False), ("copilot", "GitHub Copilot", False), ],
            activated={"codex": {"status": "healthy"}},
            probes={"codex": {"status": "configured", "detail": "trust the hook in /hooks"}},
        )
        codex_line = next(line for line in rendered.splitlines() if line.strip().startswith("Codex"))
        self.assertIn("configured", codex_line)
        self.assertNotIn("activated", codex_line)
        self.assertIn("trust the hook in /hooks", rendered)

    def test_success_cta_includes_host_onboarding_cards(self):
        stream = io.StringIO()
        reporter = BOOTSTRAP.InstallReporter(stream=stream)
        with unittest.mock.patch.object(
            BOOTSTRAP,
            "detect_install_hosts",
            return_value=[("claude", "Claude Code", True), ("codex", "Codex", False), ("grok", "Grok", False), ("gemini", "Gemini", False), ("copilot", "GitHub Copilot", False), ],
        ):
            reporter.success(Path("/project"), {"commit": "d" * 40, "status": "healthy", "components": {}}, {"claude": {"status": "healthy"}}, repository="owner/repo", )
        output = stream.getvalue()
        self.assertNotIn("Host onboarding cards:", output)
        self.assertNotIn("file/hook", output)
        self.assertNotIn("Caveman", output)
        loud = io.StringIO()
        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_VERBOSE": "1"}, clear=False), \
                unittest.mock.patch.object(
                    BOOTSTRAP,
                    "detect_install_hosts",
                    return_value=[("claude", "Claude Code", True), ("codex", "Codex", False), ("grok", "Grok", False), ("gemini", "Gemini", False), ("copilot", "GitHub Copilot", False), ],
                ):
            verbose = BOOTSTRAP.InstallReporter(stream=loud)
            verbose.success(Path("/project"), {"commit": "d" * 40, "status": "healthy", "components": {}}, {"claude": {"status": "healthy"}}, repository="owner/repo", )
        cards = loud.getvalue()
        self.assertIn("Host onboarding cards:", cards)
        self.assertIn("marketplace/plugin", cards)
        self.assertIn("file/hook", cards)
        self.assertIn("First-session brief:", cards)
        self.assertIn("Caveman + Ponytail", cards)
        self.assertEqual(1, cards.count("how:"))
        self.assertEqual(1, cards.count("gap:"))

    def test_first_session_brief_lists_landed_untracked_and_three_next_actions(self):
        with_clients = BOOTSTRAP.format_first_session_brief(clients={"codex": {"status": "healthy"}})
        self.assertIn("First-session brief:", with_clients)
        self.assertIn("To get started:", with_clients)
        # #6325: the heading introduces the steps; it never dangles after them.
        self.assertLess(with_clients.index("First-session brief:"), with_clients.index("1. "))
        self.assertTrue(with_clients.rstrip().endswith("reversible edit)."))
        self.assertIn("Open one activated host (codex)", with_clients)
        self.assertIn("chaos-engine", with_clients)
        self.assertIn("sample task", with_clients)
        generic = BOOTSTRAP.format_first_session_brief(clients={})
        self.assertIn("Open any supported host", generic)
        self.assertLessEqual(len(with_clients.splitlines()), 8)
        landed = "\n".join(BOOTSTRAP.format_landed_untracked_lines())
        self.assertIn("Landed:", landed)
        self.assertIn("Untracked:", landed)

    def test_confirmation_callbacks_reach_dependencies_maven_and_activation(self):
        bootstrap = (installer_entry(ROOT, "bootstrap.py")).read_text(encoding="utf-8")
        def _split_text(path: Path) -> str:
            folder = path.parent / f"{path.stem}_parts"
            chunks = [path.read_text(encoding="utf-8")]
            if folder.is_dir():
                chunks.extend(item.read_text(encoding="utf-8") for item in sorted(folder.glob("*.py")))
            return "".join(chunks)

        installer = _split_text(installer_entry(ROOT, "install.py"))
        dependencies = _split_text(runtime_root(ROOT) / "dependencies.py")
        hosts = _split_text(runtime_root(ROOT) / "hosts.py")
        self.assertIn("reporter=reporter", bootstrap)
        self.assertIn("confirmer=confirm", bootstrap)
        self.assertIn("confirmer=confirmer", installer)
        self.assertIn("Download {name} runtime", dependencies)
        self.assertIn("Install {tool} package", dependencies)
        self.assertIn("Activate {name} plugin for {client}", hosts)



HOSTS = load("chaos_engine_hosts_ux", runtime_root(ROOT) / "hosts.py")


class _Tty(io.StringIO):
    encoding = "utf-8"

    def isatty(self):
        return True


class InstallerVisualLanguage6325Tests(unittest.TestCase):
    """#6325 installer polish: shared glyphs, color policy, pipe safety, summary."""

    def _clean_env(self, **extra):
        environment = {
            key: value for key, value in os.environ.items()
            if key not in {"NO_COLOR", "CHAOS_ENGINE_ASCII", "CHAOS_ENGINE_VERBOSE", "CI", "GITHUB_ACTIONS", "CHAOS_ENGINE_BRAND_SHOWN", "CHAOS_ENGINE_JSON", "CHAOS_ENGINE_QUIET", "CHAOS_ENGINE_COLOR", "FORCE_COLOR", }
        }
        environment["TERM"] = "xterm-256color"
        environment.update(extra)
        return environment

    def test_color_policy_follows_no_color_spec_term_and_tty(self):
        enabled = BOOTSTRAP.terminal_color_enabled
        self.assertTrue(enabled(tty=True, environ={"TERM": "xterm"}))
        self.assertFalse(enabled(tty=False, environ={"TERM": "xterm"}))
        self.assertFalse(enabled(tty=True, environ={"TERM": "xterm", "NO_COLOR": "1"}))
        # no-color.org: only a present *and non-empty* NO_COLOR disables color.
        self.assertTrue(enabled(tty=True, environ={"TERM": "xterm", "NO_COLOR": ""}))
        self.assertFalse(enabled(tty=True, environ={"TERM": "dumb"}))

    def test_status_glyphs_have_ascii_fallback_and_words(self):
        kinds = ("ok", "fail", "warn", "info", "pending", "running")
        for kind in kinds:
            with self.subTest(kind=kind):
                ascii_glyph = BOOTSTRAP.status_glyph(kind, unicode=False)
                self.assertEqual(1, len(ascii_glyph))
                ascii_glyph.encode("ascii")
                self.assertTrue(BOOTSTRAP.STATUS_WORDS[kind])
        # ASCII "done" must never look like a failure mark.
        self.assertNotEqual("x", BOOTSTRAP.status_glyph("ok", unicode=False))
        self.assertEqual("✓", BOOTSTRAP.status_glyph("ok", unicode=True))
        self.assertEqual("✗", BOOTSTRAP.status_glyph("fail", unicode=True))
        self.assertNotEqual(BOOTSTRAP.status_glyph("ok", unicode=False), BOOTSTRAP.status_glyph("fail", unicode=False), )

    def test_ascii_env_forces_ascii_checklist_on_utf8_tty(self):
        stream = _Tty()
        environment = self._clean_env(CHAOS_ENGINE_ASCII="1", NO_COLOR="1")
        with unittest.mock.patch.dict(os.environ, environment, clear=True), \
                unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=lambda: 1.0, environ=environment)
            reporter.start("Resolve source", remaining=("Download source",))
            reporter.complete("Resolve source", remaining=("Download source",))
            reporter.close()
        output = stream.getvalue()
        self.assertNotIn("✓", output)
        self.assertNotIn("█", output)
        self.assertIn("[+] Resolve source", output)

    def test_pipe_ticker_writes_plain_heartbeat_never_ansi_frames(self):
        class Clock:
            now = 0.0

            def __call__(self):
                return self.now

        clock = Clock()
        stream = io.StringIO()
        with unittest.mock.patch.dict(os.environ, self._clean_env(), clear=True), \
                unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=clock)
            reporter.start("Download source")
            reporter.begin_download(1000)
        reporter._stop = unittest.mock.Mock()
        stream.seek(0)
        stream.truncate(0)
        clock.now = 2.0
        reporter.downloaded(100)
        reporter._stop.wait.side_effect = (False, True)
        reporter._ticker()
        self.assertEqual("", stream.getvalue(), "a healthy pipe transfer stays quiet")
        clock.now = 30.0
        reporter._stop.wait.side_effect = (False, True)
        reporter._ticker()
        output = stream.getvalue()
        self.assertIn("waiting for data", output)
        self.assertIn("Download source", output)
        self.assertNotIn("\x1b", output)
        self.assertEqual(1, len(output.splitlines()))

    def test_pipe_steps_carry_a_step_counter(self):
        stream = io.StringIO()
        with unittest.mock.patch.dict(os.environ, self._clean_env(), clear=True):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=lambda: 1.0)
            reporter.start("Resolve source", remaining=("Download source",))
            reporter.complete("Resolve source", remaining=("Download source",))
            reporter.start("Download source", remaining=())
        output = stream.getvalue()
        self.assertNotIn("START", output)
        self.assertIn("[1/2] DONE  Resolve source", output)
        self.assertNotIn("[2/2]", output)

    def test_pipe_trace_detail_is_hidden_unless_verbose(self):
        quiet = io.StringIO()
        with unittest.mock.patch.dict(os.environ, self._clean_env(), clear=True):
            reporter = BOOTSTRAP.InstallReporter(stream=quiet, clock=lambda: 1.0)
            reporter.trace("run uv python install 3.14.7")
        self.assertNotIn("run uv python install", quiet.getvalue())
        self.assertEqual("run uv python install 3.14.7", reporter.traces[-1][1])
        loud = io.StringIO()
        with unittest.mock.patch.dict(os.environ, self._clean_env(CHAOS_ENGINE_VERBOSE="1"), clear=True):
            reporter = BOOTSTRAP.InstallReporter(stream=loud, clock=lambda: 1.0)
            reporter.trace("run uv python install 3.14.7")
        self.assertIn("run uv python install 3.14.7", loud.getvalue())

    def test_verbose_flag_is_parsed_and_forwarded_by_the_posix_wrapper(self):
        args = BOOTSTRAP.parser().parse_args(["--repository", "owner/repo", "--verbose"])
        self.assertTrue(args.verbose)
        self.assertFalse(BOOTSTRAP.parser().parse_args(["--repository", "owner/repo"]).verbose)
        wrapper = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn("--verbose", wrapper)

    def test_tty_spinner_advances_and_ascii_uses_plain_frames(self):
        # NO_COLOR still redraws. Colour stays off. Dim may remain. ASCII frames do not.
        stream = _Tty()
        environment = self._clean_env(NO_COLOR="1", CHAOS_ENGINE_ASCII="1")
        with unittest.mock.patch.dict(os.environ, environment, clear=True), \
                unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=lambda: 1.0, environ=environment)
            reporter.start("Download source", remaining=("Install core",))
            first = [line for line in stream.getvalue().splitlines() if "running" in line][-1]
            reporter._frame += 1
            reporter._render_locked()
            second = [line for line in stream.getvalue().splitlines() if "running" in line][-1]
            reporter.close()
        self.assertIn(f"[{BOOTSTRAP.SPINNER_ASCII[0]}]", first)
        self.assertIn(f"[{BOOTSTRAP.SPINNER_ASCII[1]}]", second)
        self.assertNotRegex(first, r"\x1b\[[0-9;]*m")
        self.assertNotRegex(second, r"\x1b\[[0-9;]*m")
        self.assertRegex(stream.getvalue(), r"\x1b\[\d+F")
        self.assertIn("\x1b[2m", stream.getvalue())
        self.assertNotRegex(stream.getvalue(), r"\x1b\[(?!0m|1m|2m|22m)[0-9;]*m")
        self.assertNotIn("⠋", stream.getvalue())
        colored = _Tty()
        colored_env = self._clean_env()
        with unittest.mock.patch.dict(os.environ, colored_env, clear=True), \
                unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=colored, clock=lambda: 1.0, environ=colored_env)
            reporter.start("Download source", remaining=("Install core",))
            first = [line for line in colored.getvalue().splitlines() if "running" in line][-1]
            reporter._frame += 1
            reporter._render_locked()
            second = [line for line in colored.getvalue().splitlines() if "running" in line][-1]
            reporter.close()
        self.assertIn(f"[{BOOTSTRAP.SPINNER_UNICODE[0]}]", first)
        self.assertIn(f"[{BOOTSTRAP.SPINNER_UNICODE[1]}]", second)

    def test_tty_checklist_aligns_durations_in_one_column(self):
        stream = _Tty()
        environment = self._clean_env(NO_COLOR="1")
        with unittest.mock.patch.dict(os.environ, environment, clear=True), \
                unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=lambda: 1.0, environ=environment)
            reporter.start("Resolve source", remaining=("Provision dependencies",))
            reporter.complete("Resolve source", remaining=("Provision dependencies",))
            reporter.start("Provision dependencies", remaining=())
            reporter.complete("Provision dependencies", remaining=())
            reporter.close()
        rows = [line.replace("\x1b[K", "") for line in stream.getvalue().splitlines() if line.startswith("  [") and not line.startswith("  [+") and "00:00" in line]
        last_resolve = [row for row in rows if "Resolve source" in row][-1]
        last_provision = [row for row in rows if "Provision dependencies" in row][-1]
        self.assertEqual(last_resolve.index("00:00"), last_provision.index("00:00"))

    def test_tty_summary_stays_within_18_lines_and_moves_the_receipt(self):
        """#133: width 80 tty summary, from the readiness line, is at most 18 lines.

        Receipt text moves to install-receipt.json. The four log lines are a
        separate test. Inactive hosts, the first-session brief, and onboarding
        cards stay behind --verbose.
        """
        stream = _Tty()
        environment = self._clean_env(NO_COLOR="1", COLUMNS="80")
        project = Path("/tmp/ce133s")
        project.mkdir(parents=True, exist_ok=True)
        detected = [("claude", "Claude Code", True), ("codex", "Codex", False), ("grok", "Grok", False), ("gemini", "Gemini", False), ("copilot", "GitHub Copilot", False), ]
        with unittest.mock.patch.dict(os.environ, environment, clear=True), \
                unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None), \
                unittest.mock.patch.object(BOOTSTRAP, "detect_install_hosts", return_value=detected):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=lambda: 1.0, environ=environment)
            reporter.success(project, {"commit": "e" * 40, "status": "healthy", "components": {"core": {"status": "healthy"}}, }, {"claude": {"status": "healthy"}}, repository="ShaftHQ/chaosengine-harness", )
        visible = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", stream.getvalue())
        lines = visible.splitlines()
        starts = [index for index, line in enumerate(lines) if "Installed in" in line]
        self.assertTrue(starts, visible)
        tail = lines[starts[-1]:]
        while tail and not tail[-1].strip():
            tail.pop()
        self.assertLessEqual(len(tail), 18, "\n".join(tail))
        self.assertNotIn("Resolved commit:", visible)
        self.assertNotIn("Full install trace:", visible)
        self.assertNotIn("Installation Successful!", visible)
        self.assertNotIn("Installed with warnings", visible)
        self.assertNotIn("Caveman", visible)
        self.assertNotIn("file/hook", visible)
        self.assertNotIn("First-session brief:", visible)
        self.assertNotIn("Host onboarding cards:", visible)
        self.assertNotIn("gemini", visible)
        self.assertIn("claude (active)", visible)
        self.assertIn(".chaos-engine-state/install-receipt.json", visible)
        self.assertIn("Next", visible)
        self.assertIn("/chaos-engine", visible)
        self.assertNotIn("uninstall", visible.casefold())
        receipt = json.loads((project / ".chaos-engine-state" / "install-receipt.json").read_text(encoding="utf-8"))
        self.assertEqual({"clients", "commit", "doctorHealthy", "doctorStatus", "doctorTotal", "trace", "version"}, set(receipt), )
        self.assertEqual("e" * 40, receipt["commit"])
        self.assertEqual("healthy", receipt["doctorStatus"])
        self.assertEqual(1, receipt["doctorHealthy"])
        self.assertEqual(1, receipt["doctorTotal"])
        self.assertEqual({"claude": {"status": "healthy"}}, receipt["clients"])
        self.assertTrue(receipt["trace"].endswith(".chaos-engine-state/install-trace.json"))

    def test_tty_success_keeps_the_mark_on_the_final_frame(self):
        """#135: close() wipes the live region, and the finished frame draws the mark again."""
        stream = _Tty()
        environment = self._clean_env(NO_COLOR="1", COLUMNS="120", TERM="xterm")
        project = Path("/tmp/ce135-final")
        project.mkdir(parents=True, exist_ok=True)
        version = (BOOTSTRAP._local_git_version(ROOT) or (ROOT / "VERSION").read_text(encoding="utf-8").strip())  # #475
        with unittest.mock.patch.dict(os.environ, environment, clear=True), \
                unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None), \
                unittest.mock.patch.object(BOOTSTRAP, "detect_install_hosts", return_value=[("grok", "Grok", True)], ):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=lambda: 1.0, environ=environment)
            reporter.announce(project, "ShaftHQ/chaosengine-harness", "main")
            reporter.start("Resolve source", remaining=())
            reporter.success(project, {"commit": "a" * 40, "status": "healthy", "components": {"core": {"status": "healthy"}}, }, {"grok": {"status": "healthy"}}, repository="ShaftHQ/chaosengine-harness", )
        final = re.split(r"\x1b\[\d+F", stream.getvalue())[-1]
        plain = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", final)
        plain = re.sub(r"\x1b\[\?[0-9;]*[hl]", "", plain)
        glyph = BOOTSTRAP.BRAND_MARK_WIDE[0][0]
        self.assertIn(glyph, plain)
        self.assertTrue(plain.lstrip().startswith(glyph.lstrip()), plain[:240])
        self.assertIn(version, plain)
        self.assertIn("Project", plain)
        self.assertIn("Installed in", plain)

    def test_codex_hook_trust_is_one_action_line(self):
        """#133: a host that still needs /hooks trust gets one action line and its doc link."""
        detected = [("claude", "Claude Code", False), ("codex", "Codex", True), ("grok", "Grok", False), ("gemini", "Gemini", False), ("copilot", "GitHub Copilot", False), ]
        with unittest.mock.patch.object(BOOTSTRAP, "detect_install_hosts", return_value=detected):
            report = BOOTSTRAP.format_install_report(
                project=Path("/project"),
                doctor_status="healthy",
                healthy=1,
                total=1,
                commit="f" * 40,
                clients={"codex": {"status": "healthy"}},
                repository="ShaftHQ/chaosengine-harness",
                source_label=None,
                elapsed="00:01",
                unicode=True,
                width=80,
                probes={"codex": {"status": "configured", "detail": "trust the hook in /hooks"}},
                show_receipt_lines=False,
            )
        guide = "https://shafthq.github.io/docs/agentic/chaos-engine"
        rows = report.splitlines()
        action_at = next(index for index, line in enumerate(rows) if "run /hooks once" in line)
        self.assertIn("codex (needs /hooks trust)", report)
        self.assertIn(guide, rows[action_at + 1])
        self.assertNotIn("Guide", rows[action_at + 1])
        self.assertNotIn("gemini", report)
        self.assertNotIn("Resolved commit:", report)
        self.assertLessEqual(len(report[report.index("Installed in"):].splitlines()), 18, )

    def test_log_summary_keeps_the_four_receipt_lines(self):
        """#133: log mode still prints the four receipt lines unchanged."""
        stream = io.StringIO()
        project = Path("/tmp/ce133s")
        commit = "e" * 40
        with unittest.mock.patch.dict(os.environ, self._clean_env(), clear=True), \
                unittest.mock.patch.object(BOOTSTRAP, "detect_install_hosts", return_value=[("claude", "Claude Code", True)], ):
            reporter = BOOTSTRAP.InstallReporter(stream=stream)
            reporter.success(project, {"commit": commit, "status": "healthy", "components": {"core": {"status": "healthy"}}, }, {"claude": {"status": "healthy"}}, repository="ShaftHQ/chaosengine-harness", )
        output = stream.getvalue()
        trace = (project / ".chaos-engine-state" / "install-trace.json").as_posix()
        self.assertIn(f"Resolved commit: {commit}", output)
        self.assertIn("Doctor: healthy (1/1 components healthy)", output)
        self.assertEqual(reporter.install_receipt["trace"], trace)
        merged = BOOTSTRAP.attach_install_receipt({"status": "installed", "commit": commit}, reporter, )
        self.assertEqual(commit, merged["commit"])
        self.assertEqual(reporter.install_receipt, merged["installReceipt"])
        self.assertIn("Clients: claude", output)
        self.assertIn(f"Full install trace: {trace}", output)
        self.assertIn("Installed in", output)

    def test_summary_headline_reflects_unhealthy_doctor_without_color(self):
        stream = io.StringIO()
        with unittest.mock.patch.dict(os.environ, self._clean_env(), clear=True):
            reporter = BOOTSTRAP.InstallReporter(stream=stream)
            reporter.success(Path("/project"), {"commit": "c" * 40, "status": "degraded", "components": {"core": {"status": "healthy"}, "memory": {"status": "broken"}}}, {"codex": {"status": "healthy"}}, repository="ShaftHQ/SHAFT_ENGINE", )
        output = stream.getvalue()
        self.assertNotIn("Installation Successful!", output)
        self.assertNotIn("Installed with warnings", output)
        self.assertIn("Installation failed", output)
        self.assertIn("Doctor degraded (1/2)", output)
        self.assertIn("Fix locally with your agent", output)
        self.assertIn("--copy-prompt", output)
        self.assertRegex(output, r"\.chaos-engine-state/agent-prompt-[0-9TZ]+-[0-9a-f]+\.md")
        self.assertNotIn("Continue ChaosEngine install in this folder.", output)
        self.assertNotIn("│", output)
        self.assertNotIn("Ask the user before opening or updating an upstream issue or PR, or pushing.", output, )
        self.assertNotIn("\x1b", output)

    def test_summary_rows_are_aligned_and_next_steps_are_numbered(self):
        stream = io.StringIO()
        with unittest.mock.patch.dict(os.environ, self._clean_env(CHAOS_ENGINE_ASCII="1"), clear=True):
            reporter = BOOTSTRAP.InstallReporter(stream=stream)
            reporter.success(Path("/project"), {"commit": "d" * 40, "status": "healthy", "components": {"core": {"status": "healthy"}}}, {"claude": {"status": "healthy"}}, repository="ShaftHQ/SHAFT_ENGINE", )
        output = stream.getvalue()
        report = output[output.index("Installed in"):]
        self.assertRegex(report, r"Installed in .+ - Doctor healthy \(1/1\)")
        self.assertIn("claude (active)", report)
        self.assertIn("    1. Open claude in this project and invoke /chaos-engine", report)
        self.assertIn("    2. Run python3 .chaos-engine/install.py doctor --project . anytime", report)
        self.assertNotIn("    3. ", report)
        self.assertLessEqual(len(report.splitlines()), 18)
        for line in report.splitlines():
            if re.match(r"  (Hosts|Guide|Receipt) {2,}\S", line):
                self.assertEqual(" ", line[12], line)
                self.assertNotEqual(" ", line[13], line)

    def test_failure_block_always_names_cause_and_next_fix(self):
        stderr = io.StringIO()
        with unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr), \
                unittest.mock.patch.dict(os.environ, self._clean_env(CHAOS_ENGINE_ASCII="1"), clear=True):
            BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", RuntimeError("dependency command failed: npm: error: EACCES"), "owner/repo", )
        err = stderr.getvalue()
        self.assertIn("Installation failed", err)
        self.assertIn("Fix locally with your agent", err)
        self.assertIn("issues/new?", err)
        self.assertIn("EACCES", err)
        self.assertNotIn("│", err)
        self.assertNotIn("\x1b", err)

    def test_cancelled_install_keeps_the_short_resume_text(self):
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.object(BOOTSTRAP.sys, "stderr", stderr), \
                unittest.mock.patch.dict(os.environ, self._clean_env(), clear=True):
            project = Path(tmp)
            BOOTSTRAP.emit_install_failure("CE-INSTALL-CANCELLED", BOOTSTRAP.InstallCancelled("declined"), "owner/repo", project=project, )
            self.assertIn("Installation interrupted", stderr.getvalue())
            self.assertFalse((project / ".chaos-engine-state" / "failure-report.txt").exists())
            self.assertNotIn("Report upstream", stderr.getvalue())

    def test_copy_prompt_is_opt_in_and_picks_one_native_tool(self):
        self.assertEqual("off", BOOTSTRAP.copy_prompt_mode({}, tty=True))
        self.assertEqual("off", BOOTSTRAP.copy_prompt_mode({"CHAOS_ENGINE_COPY_PROMPT": "1"}, tty=False), )
        self.assertEqual("off", BOOTSTRAP.copy_prompt_mode({"CHAOS_ENGINE_COPY_PROMPT": "1", "CI": "true"}, tty=True), )
        self.assertEqual("native", BOOTSTRAP.copy_prompt_mode({"CHAOS_ENGINE_COPY_PROMPT": "1"}, tty=True), )
        self.assertEqual("osc52", BOOTSTRAP.copy_prompt_mode({"CHAOS_ENGINE_COPY_PROMPT": "osc52"}, tty=True), )
        found = {"pbcopy", "wl-copy", "xclip", "xsel", "clip", "powershell"}

        def which(name: str) -> str | None:
            return f"/bin/{name}" if name in found else None

        self.assertEqual(["pbcopy"], BOOTSTRAP._clipboard_argv("darwin", which))
        self.assertEqual(["wl-copy"], BOOTSTRAP._clipboard_argv("linux", which))
        self.assertEqual(["clip"], BOOTSTRAP._clipboard_argv("win32", which))
        self.assertEqual(["xclip", "-selection", "clipboard"], BOOTSTRAP._clipboard_argv("linux", lambda name: "/bin/xclip" if name == "xclip" else None), )
        self.assertEqual(["xsel", "--clipboard"], BOOTSTRAP._clipboard_argv("linux", lambda name: "/bin/xsel" if name == "xsel" else None), )
        calls: list[list[str]] = []

        def run(argv, input=None, check=False, **_kwargs):  # noqa: A002 - subprocess.run signature
            calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 0)

        stderr = io.StringIO()
        quiet_env = self._clean_env()
        for key in ("CHAOS_ENGINE_FILE_ISSUE", "CHAOS_ENGINE_COPY_PROMPT", "GITHUB_TOKEN", "GH_TOKEN"):
            quiet_env.pop(key, None)
        with unittest.mock.patch.object(BOOTSTRAP.subprocess, "run", run), \
                unittest.mock.patch.dict(os.environ, quiet_env, clear=True):
            BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", RuntimeError("disk full"), "owner/repo", )
        self.assertEqual([], calls)

        class _TtyStream(io.StringIO):
            def isatty(self) -> bool:
                return True

        tty_stream = _TtyStream()
        env = self._clean_env(CHAOS_ENGINE_COPY_PROMPT="osc52", CHAOS_ENGINE_HYPERLINKS="0")
        for key in ("CHAOS_ENGINE_FILE_ISSUE", "GITHUB_TOKEN", "GH_TOKEN"):
            env.pop(key, None)
        with unittest.mock.patch.object(BOOTSTRAP.subprocess, "run", run), \
                unittest.mock.patch.dict(os.environ, env, clear=True), \
                unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=tty_stream, environ=env)
            reporter.start("Download source", remaining=("Install core",))
            reporter.fail("disk full")
            BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", RuntimeError("disk full"), "owner/repo", reporter=reporter, )
        self.assertTrue(calls)
        self.assertTrue(all(call and call[0].endswith("git") for call in calls))
        self.assertIn("\x1b]52;c;", tty_stream.getvalue())
        self.assertIn("copied to clipboard", tty_stream.getvalue())

    def test_failure_marks_the_running_step_failed_on_pipe_and_tty(self):
        pipe = io.StringIO()
        with unittest.mock.patch.dict(os.environ, self._clean_env(), clear=True):
            reporter = BOOTSTRAP.InstallReporter(stream=pipe, clock=lambda: 1.0)
            reporter.start("Provision dependencies", remaining=("Verify installation",))
            reporter.fail()
        self.assertIn("[1/2] FAIL  Provision dependencies", pipe.getvalue())
        tty = _Tty()
        environment = self._clean_env(NO_COLOR="1", CHAOS_ENGINE_ASCII="1")
        with unittest.mock.patch.dict(os.environ, environment, clear=True), \
                unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            reporter = BOOTSTRAP.InstallReporter(stream=tty, clock=lambda: 1.0, environ=environment)
            reporter.start("Provision dependencies", remaining=("Verify installation",))
            reporter.fail()
            reporter.close()
        last = [line for line in tty.getvalue().splitlines() if "Provision dependencies" in line and not line.startswith("  [+")][-1]
        self.assertIn("[x] Provision dependencies", last)
        self.assertIn("failed", last)
        self.assertNotIn("running", last)

    def test_failure_panel_uses_the_live_step_count(self):
        stderr = io.StringIO()
        with unittest.mock.patch.dict(os.environ, self._clean_env(), clear=True):
            reporter = BOOTSTRAP.InstallReporter(stream=stderr, clock=lambda: 1.0)
            reporter.complete("Resolve source", remaining=("Download source", "Install core", "Provision dependencies", "Verify installation", "Activate clients", ))
            reporter.complete("Download source", remaining=("Install core", "Provision dependencies", "Verify installation", "Activate clients", ))
            reporter.complete("Install core", remaining=("Provision dependencies", "Verify installation", "Activate clients", ))
            reporter.start("Provision dependencies", remaining=("Verify installation", "Activate clients"))
            reporter.fail("dependency command failed")
            reporter.close()
            BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", RuntimeError("dependency command failed"), "owner/repo", reporter=reporter, )
        self.assertIn("Installation failed at step 4/6: Provision dependencies", stderr.getvalue())

    def test_harden_stream_encoding_replaces_unencodable_text_on_legacy_consoles(self):
        class Legacy:
            encoding = "cp1252"
            errors = "strict"

            def __init__(self):
                self.calls = []

            def reconfigure(self, **kwargs):
                self.calls.append(kwargs)

        legacy = Legacy()
        BOOTSTRAP.harden_stream_encoding(legacy)
        self.assertEqual([{"errors": "replace"}], legacy.calls)
        modern = Legacy()
        modern.encoding = "utf-8"
        BOOTSTRAP.harden_stream_encoding(modern)
        self.assertEqual([], modern.calls)
        BOOTSTRAP.harden_stream_encoding(object())  # no reconfigure: must not raise


class DoctorDigestParity6325Tests(unittest.TestCase):
    """#6325: doctor rows and status --digest rows share one severity grammar."""

    def test_doctor_host_warnings_use_bracketed_severity_rows(self):
        document = {"status": "healthy", "commit": "a" * 40, "components": {"core": {"status": "healthy"}}, "kernel": {"capabilities": {"grok": {"processExit2Honored": False, "blockingGap": "GAP-EXIT2: verify host trust."}}}, }
        rendered = INSTALL.format_health_report(document)
        self.assertIn("[warning] host/grok — GAP-EXIT2: verify host trust.", rendered)
        self.assertFalse(any(line.startswith("warning  ") for line in rendered.splitlines()))
        self.assertIn("host/grok: GAP-EXIT2: verify host trust.", INSTALL.format_fix_next_only(document))

    def test_digest_rows_match_doctor_rows(self):
        broken = HOSTS.doctor_digest({
            "status": "recovery-required",
            "components": {"core": {"status": "recovery-required", "taskImpact": "required", "fixNext": "repair core"}, "memory": {"status": "broken", "taskImpact": "advisory", "fixNext": "repair memory"}, "hooks": {"status": "healthy"}, },
        })
        lines = broken.splitlines()
        self.assertEqual("ChaosEngine doctor: recovery-required; 2 failing", lines[0])
        self.assertIn("[error] core — recovery-required", lines)
        self.assertIn("  fix-next: repair core", lines)
        self.assertIn("[warning] memory — broken (advisory)", lines)
        self.assertNotIn("hooks", broken)


class InstallerPalaceAndIgnoreTests(unittest.TestCase):
    """#164 install slice: resolved palace and the nine host ignore trees."""

    HOST_TREES = (".agents/", ".claude/", ".codex/", ".cursor/", ".gemini/", ".github/hooks/", ".grok/", ".opencode/", "plugins/", )

    def test_graphify_ignore_seeds_every_host_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            INSTALL.seed_graphify_ignore(project)
            lines = (project / ".graphifyignore").read_text(encoding="utf-8").splitlines()
        for entry in self.HOST_TREES:
            self.assertIn(entry, lines)
        for entry in (".chaos-engine/", ".memory/", "graphify-out/"):
            self.assertIn(entry, lines)

    def test_central_palace_skips_checkout_mempalace(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            central = Path(temporary) / "central-palace"
            central.mkdir()
            controller = unittest.mock.Mock()
            controller.mempalace_project_palace.return_value = (project / ".git" / "chaos-engine" / "mempalace")
            legacy = "SHA" + "FT_MEMPALACE"
            with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_MEMPALACE": str(central.resolve())}, clear=False):
                os.environ.pop(legacy, None)
                created = INSTALL.initialize_account_project_palace(project, controller, HOSTS)
                self.assertTrue(created)
                self.assertFalse((project / ".chaos-engine-state" / "mempalace").exists())
                self.assertTrue((central / "sqlite_exact.sqlite3").is_file())
                finding = INSTALL._mempalace_sqlite_missing_finding(project)
        self.assertIsNone(finding)

    def test_research_note_scrubs_the_captured_hostname(self):
        text = (ROOT / "docs/research/2026-11-21-installer-revamp/research-full.md").read_text(encoding="utf-8")
        self.assertNotIn("TheMohie-ROG-Zephyrus-G14-GA401QM-GA401QM", text)
        self.assertIn("<user>@<host>", text)


if __name__ == "__main__":
    unittest.main()


class TestIssue524FirstRunCardAndWsl(unittest.TestCase):
    def test_install_sh_has_wsl_detection_block(self):
        """install.sh detects WSL via /proc/version containing microsoft or WSL."""
        shell = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn("ce_is_wsl", shell)
        self.assertIn("/proc/version", shell)
        self.assertIn("microsoft", shell)
        self.assertIn("WSL", shell)

    def test_install_sh_has_9p_warning_and_cache_override(self):
        """install.sh warns about 9P and sets CE_CACHE_BASE on WSL /mnt/ paths."""
        shell = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn("/mnt/", shell)
        self.assertIn("CE_CACHE_BASE", shell)
        self.assertIn("XDG_CACHE_HOME", shell)
        self.assertIn(".cache/chaosengine", shell)

    def test_install_sh_first_run_card_on_tty(self):
        """First-run card shows on interactive TTY, stays quiet on non-interactive."""
        shell = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn("_ce_show_card", shell)
        self.assertIn("-t 1", shell)
        self.assertIn("-t 0", shell)
        self.assertIn("_ce_has_flags", shell)

    def test_install_ps1_long_paths_enabled_check(self):
        """install.ps1 checks LongPathsEnabled and prints fix hint when missing."""
        ps1 = (ROOT / "install.ps1").read_text(encoding="utf-8")
        self.assertIn("LongPathsEnabled", ps1)
        self.assertIn("Write-Warning", ps1)

    def test_install_ps1_skip_windows_store_python(self):
        """install.ps1 does not select WindowsApps\\python3.exe."""
        ps1 = (ROOT / "install.ps1").read_text(encoding="utf-8")
        self.assertIn("windowsapps", ps1.lower())

    def test_install_ps1_finally_removes_staging_dir(self):
        """install.ps1 finally block removes work staging directory and omits whole-tree rollback."""
        ps1 = (ROOT / "install.ps1").read_text(encoding="utf-8")
        self.assertIn("finally {", ps1)
        self.assertIn("Remove-Item -LiteralPath $work -Recurse -Force", ps1)
        self.assertNotIn("Save-ChaosEngineRollbackBytes", ps1)
        self.assertNotIn("Restore-ChaosEngineRollbackBytes", ps1)


class InstallerUxPolish594Test(unittest.TestCase):
    """Consolidated #594 summary bugs, IDE redraw, narrow hosts, warm dependency cache."""

    def test_summary_redraw_narrow_hosts_warm_cache_and_interrupt(self):
        import io
        from unittest import mock
        import runtime.dependencies as dependencies
        from runtime.repo_layout import installer_entry

        boot_spec = importlib.util.spec_from_file_location("ce_bootstrap_594", installer_entry(ROOT, "bootstrap.py"))
        boot = importlib.util.module_from_spec(boot_spec)
        boot_spec.loader.exec_module(boot)

        def visible_len(text: str) -> int:
            plain, i = "", 0
            while i < len(text):
                if text.startswith("\x1b[", i) or text.startswith("\x1b]", i):
                    i += 2
                    while i < len(text) and text[i] not in "\x07":
                        if text[i].isalpha() and text[i - 1] != "]":
                            i += 1
                            break
                        i += 1
                    continue
                plain += text[i]
                i += 1
            return len(plain)

        class _Tty(io.StringIO):
            def isatty(self) -> bool: return True

        with unittest.mock.patch.object(boot, "detect_install_hosts", return_value=[]):
            rep0 = boot.format_install_report(project=Path("/project"), doctor_status="healthy", healthy=1, total=1, commit="a" * 40, clients={}, repository="ShaftHQ/chaosengine-harness", source_label=None, elapsed="00:01")
        self.assertIn("No supported AI agent", rep0)
        self.assertNotIn("Traceback", rep0)

        rep_deg = boot.format_install_report(project=Path("/project"), doctor_status="healthy", healthy=19, total=20, commit="b" * 40, clients={"claude": {"status": "healthy"}}, attention=(("mempalace-config", "degraded", "disagree", "python3 .chaos-engine/install.py repair --project . --component mempalace"),), repository="ShaftHQ/chaosengine-harness", source_label=None, elapsed="00:02", unicode=True)
        self.assertNotIn("Doctor healthy", rep_deg)
        self.assertIn("19/20", rep_deg)
        self.assertIn("Fix:", rep_deg)
        self.assertIn("repair --project . --component mempalace", rep_deg)

        with unittest.mock.patch.object(boot, "detect_install_hosts", return_value=[("claude", "Claude Code", True), ("grok", "Grok", True)]):
            rep_grok = boot.format_install_report(project=Path("/project"), doctor_status="healthy", healthy=1, total=1, commit="c" * 40, clients={"claude": {"status": "healthy"}}, repository="ShaftHQ/chaosengine-harness", source_label=None, elapsed="00:01", probes={"grok": {"status": "healthy"}}, show_receipt_lines=False, width=100)
        self.assertIn("grok", rep_grok[rep_grok.index("Next"):])
        self.assertIn(".chaos-engine-state/install-trace.json", rep_grok)
        self.assertNotIn("/project/.chaos-engine-state/install-trace.json", rep_grok)

        s_jb = _Tty()
        env_jb = {"TERM": "xterm", "TERM_PROGRAM": "JetBrains-JediTerm", "COLUMNS": "60"}
        with mock.patch.dict(os.environ, env_jb, clear=True):
            r_jb = boot.InstallReporter(stream=s_jb, environ=env_jb)
            self.assertFalse(r_jb.cursor)
            r_jb.start("Resolve source", remaining=())
            r_jb.close()
        self.assertNotIn("\x1b[?2026h", s_jb.getvalue())

        s_live = _Tty()
        env_live = {"TERM": "xterm", "COLUMNS": "60"}
        with mock.patch.dict(os.environ, env_live, clear=True):
            r_live = boot.InstallReporter(stream=s_live, clock=lambda: 1.0, environ=env_live)
            r_live.detail = "x" * 120
            r_live.start("Provision dependencies", remaining=("Verify installation",))
            r_live.close()
        out_live = s_live.getvalue()
        self.assertIn("\x1b[?2026h", out_live)
        self.assertIn("\x1b[?2026l", out_live)
        for line in out_live.splitlines():
            self.assertLess(visible_len(line), 60, line)

        with mock.patch.object(boot, "detect_install_hosts", return_value=[("claude", "Claude Code", True), ("codex", "Codex", True), ("grok", "Grok", True)]):
            rep_nar = boot.format_install_report(project=Path("/project"), doctor_status="healthy", healthy=1, total=1, commit="d" * 40, clients={"claude": {}, "codex": {}, "grok": {}}, repository="ShaftHQ/chaosengine-harness", source_label=None, elapsed="00:01", width=60, unicode=False)
        for line in rep_nar.splitlines():
            self.assertLessEqual(len(line), 60, line)
        self.assertIn("claude (active)", rep_nar)
        self.assertIn("grok (active)", rep_nar)

        with tempfile.TemporaryDirectory() as tmp:
            gen = Path(tmp) / "generation"
            scripts = gen / "bootstrap" / "bin"
            scripts.mkdir(parents=True)
            (scripts / "uv").write_text("uv", encoding="utf-8")
            spec = {"tools": {"graphify": "1.0.0"}}
            (gen / ".deps-fingerprint").write_text(dependencies.deps_fingerprint(spec) + "\n", encoding="utf-8")
            rep_obj = type("Reporter", (), {"detail": None})()
            dependencies.provision_generation_runtimes(gen, Path(tmp) / "transaction", spec, opener=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("uv download ran")), reporter=rep_obj)
        self.assertIn("cached", rep_obj.detail)

        s_int = io.StringIO()
        self.assertEqual(130, boot.note_keyboard_interrupt("Download source", s_int))
        for tok in ("\x1b[?25h", "\x1b]9;4;0\x07", "Interrupted during Download source"):
            self.assertIn(tok, s_int.getvalue())
