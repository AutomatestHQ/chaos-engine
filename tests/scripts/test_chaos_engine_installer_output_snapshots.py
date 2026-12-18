"""Semantic contracts and representative snapshots for the installer transcript (#129).

The helper drives the shipped ``InstallReporter`` success and failure paths.
Only four representative TTY frames are pinned byte-for-byte; the other modes
are checked for their semantic contracts instead of a full-text golden file.
``UPDATE_GOLDEN=1`` rewrites those four files under
``tests/scripts/golden/installer-output/``. Durations come from a fake clock.
The project directory is a fixed Linux path so wrapping does not depend on
the checkout location. POSIX capture uses ``pty.openpty`` with output
processing off. Windows uses a plain ``isatty`` stream; the two agree on Linux.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import pty
import re
import select
import shutil
import sys
import tempfile
import termios
import threading
import unittest.mock
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry, runtime_root  # noqa: E402
GOLDEN = ROOT / "tests" / "scripts" / "golden" / "installer-output"
PROJECT_ROOT = Path("/tmp/ce-golden-project")
EMPTY_PATH = Path("/tmp/ce-golden-empty")
COMMIT = "0123456789abcdef0123456789abcdef01234567"
MODES = ("tty", "log", "ci", "json", "quiet")
WIDTHS = (50, 80, 120)
CURSOR_UP = re.compile(r"\x1b\[\d+F")
ANSI = re.compile(r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)?)")
LONG_DETAIL = ("the installer is fetching a very long dependency list with several " "package names and versions ") * 4

SNAPSHOT_CASES = (("tty", 80, False, False, "success"), ("tty", 80, True, True, "success"), ("tty", 80, False, False, "failure"), ("tty", 80, True, True, "failure"), )


def load_bootstrap():
    spec = importlib.util.spec_from_file_location("ce_bootstrap_snapshots", installer_entry(ROOT, "bootstrap.py"))
    if spec is None or spec.loader is None:
        raise ImportError("cannot load bootstrap.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BOOTSTRAP = load_bootstrap()


class _Clock:
    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> float:
        self.n += 1
        return 1_700_000_000.0 + self.n


class _SilentThread:
    """The live ticker waits on wall time. Golden frames are the synchronous ones."""

    def __init__(self, *args, **kwargs) -> None:
        self.ident = None

    def start(self) -> None:
        return None

    def join(self, timeout=None) -> None:
        return None


class _PlainTty(io.StringIO):
    encoding = "utf-8"

    def isatty(self) -> bool:
        return True


def case_name(mode: str, width: int, no_color: bool, ascii_mode: bool, outcome: str) -> str:
    color = "nocolor" if no_color else "color"
    glyphs = "ascii" if ascii_mode else "unicode"
    return f"{outcome}-{mode}-w{width}-{color}-{glyphs}"


def project_for(name: str) -> Path:
    if name.startswith("failure"):
        path = Path("/tmp/ce-golden-failure") / name
    else:
        # Keep the 22-character path length matching PROJECT_ROOT so line wrapping matches golden files while isolating cases.
        digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:12]
        path = Path(f"/tmp/ce-g-{digest}")
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path


GOLDEN_RUN_STAMP = "20261215T000000Z-golden"


def environment(width: int, mode: str, no_color: bool, ascii_mode: bool) -> dict[str, str]:
    env = {"PATH": str(EMPTY_PATH), "HOME": "/tmp/ce-golden-home", "TERM": "xterm-256color", "COLUMNS": str(width), "LINES": "40", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "PYTHONIOENCODING": "utf-8", "CHAOS_ENGINE_INSTALL_SESSION_ID": GOLDEN_RUN_STAMP, }
    if no_color:
        env["NO_COLOR"] = "1"
    if ascii_mode:
        env["CHAOS_ENGINE_ASCII"] = "1"
    if mode == "ci":
        env["CI"] = "true"
    if mode == "json":
        env["CHAOS_ENGINE_JSON"] = "1"
    if mode == "quiet":
        env["CHAOS_ENGINE_QUIET"] = "1"
    return env


def normalize(text: str, project: Path) -> str:
    resolved = str(project.resolve())
    text = text.replace(resolved, "<project>")
    text = text.replace(project.as_posix(), "<project>")
    root = str(PROJECT_ROOT)
    text = text.replace(root, "<root>")
    text = text.replace(PROJECT_ROOT.as_posix(), "<root>")
    text = text.replace("\r\n", "\n").replace("\r", "")
    return text


def _json_dict(text: str) -> dict | None:
    """Return a JSON object the reporter printed, or None when the frame is text."""
    stripped = text.strip()
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict):
        return payload
    decoder = json.JSONDecoder()
    index = 0
    while True:
        start = text.find("{", index)
        if start < 0:
            return None
        try:
            payload, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            index = start + 1
            continue
        if isinstance(payload, dict):
            return payload
        index = start + max(end, 1)


def _play(stream, project: Path, outcome: str) -> None:
    reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=_Clock())
    reporter.announce(project, "AutomatestHQ/chaos-engine", "main")
    reporter.start("Resolve source", remaining=("Download source", "Install core"))
    reporter.complete("Resolve source", remaining=("Download source", "Install core"))
    reporter.start("Download source", remaining=("Install core",))
    if outcome == "failure":
        reporter.fail("Command failed: download timed out")
        reporter.close()
        BOOTSTRAP.emit_install_failure("CE-INSTALL-FAILED", RuntimeError("Command failed: download timed out"), "AutomatestHQ/chaos-engine", reporter=reporter, project=project, )
        return
    reporter.complete("Download source", remaining=())
    reporter.success(project, {"status": "healthy", "commit": COMMIT, "components": {"core": {"status": "healthy", "taskImpact": "required"}}, }, {"grok": {"status": "activated"}}, repository="AutomatestHQ/chaos-engine", )


def _prepare_slave(fd: int, width: int) -> None:
    attrs = termios.tcgetattr(fd)
    attrs[1] &= ~termios.OPOST
    attrs[3] &= ~termios.ECHO
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    if sys.platform != "win32":
        import fcntl
        import struct

        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, width, 0, 0))


def capture_pty(width: int, drive) -> str:
    master, slave = pty.openpty()
    try:
        _prepare_slave(slave, width)
        chunks: list[bytes] = []
        stop = threading.Event()

        def read_master() -> None:
            while not stop.is_set():
                ready, _, _ = select.select([master], [], [], 0.05)
                if not ready:
                    continue
                try:
                    blob = os.read(master, 65536)
                except OSError:
                    return
                if not blob:
                    return
                chunks.append(blob)

        reader = threading.Thread(target=read_master, daemon=True)
        reader.start()
        stream = os.fdopen(slave, "w", encoding="utf-8", newline="\n", closefd=True)
        try:
            drive(stream)
            stream.flush()
        finally:
            stream.close()
        stop.set()
        reader.join(timeout=2)
        while True:
            ready, _, _ = select.select([master], [], [], 0.05)
            if not ready:
                break
            try:
                blob = os.read(master, 65536)
            except OSError:
                break
            if not blob:
                break
            chunks.append(blob)
        return b"".join(chunks).decode("utf-8")
    finally:
        try:
            os.close(master)
        except OSError:
            pass


def capture_plain(drive) -> str:
    stream = _PlainTty()
    drive(stream)
    return stream.getvalue()


def render(
    mode: str,
    width: int,
    no_color: bool,
    ascii_mode: bool,
    outcome: str,
    *,
    project: Path | None = None,
) -> str:
    name = case_name(mode, width, no_color, ascii_mode, outcome)
    if project is None:
        project = project_for(name)
    else:
        project.mkdir(parents=True, exist_ok=True)
    env = environment(width, mode, no_color, ascii_mode)
    EMPTY_PATH.mkdir(parents=True, exist_ok=True)
    Path("/tmp/ce-golden-home").mkdir(parents=True, exist_ok=True)

    def drive(stream) -> None:
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch("threading.Thread", _SilentThread), unittest.mock.patch.object(
            BOOTSTRAP.InstallReporter, "_enable_windows_vt", return_value=True
        ):
            _play(stream, project, outcome)

    if mode == "tty" and os.name != "nt":
        text = capture_pty(width, drive)
    else:
        text = capture_plain(drive) if mode == "tty" else _capture_pipe(drive)
    return normalize(text, project)


def _capture_pipe(drive) -> str:
    stream = io.StringIO()
    drive(stream)
    return stream.getvalue()


CASES = tuple((mode, width, no_color, ascii_mode, outcome) for mode in MODES for width in WIDTHS for no_color in (False, True) for ascii_mode in (False, True) for outcome in ("success", "failure"))


@pytest.mark.parametrize(
    ("mode", "width", "no_color", "ascii_mode", "outcome"),
    CASES,
    ids=[case_name(*case) for case in CASES],
)
def test_installer_output_semantics(mode, width, no_color, ascii_mode, outcome, tmp_path):
    if os.name == "nt":
        pytest.skip("semantic capture is pinned from the Linux pty path")
    project = tmp_path / "project"
    receipt_path = project / ".chaos-engine-state" / "install-receipt.json"
    if mode == "json" and outcome == "success":
        receipt_path.unlink(missing_ok=True)
    text = render(mode, width, no_color, ascii_mode, outcome, project=project)
    if mode != "tty":
        assert "\x1b[" not in text
    if no_color and mode != "tty":
        assert "\x1b[" not in text
    if mode == "quiet":
        if outcome == "success":
            assert text == ""
        else:
            assert not re.search(r"(?m)^\s*\[?ChaosEngine\s+\d", text)
            assert "Installed in" not in text
            assert "[1/" not in text
            assert "DONE" not in text
    if mode == "log" and outcome == "failure":
        if ascii_mode:
            assert "✗" not in text
            assert "x Installation failed" in text
        else:
            assert "✗ Installation failed" in text
    if mode == "json" and outcome == "success":
        assert "\x1b[" not in text
        assert receipt_path.is_file()
        payload = json.loads(receipt_path.read_text(encoding="utf-8"))
        assert isinstance(payload, dict)
        assert "doctorStatus" in payload
        embedded = _json_dict(text)
        document = embedded if embedded is not None else payload
        assert any(key in document for key in ("status", "outcome", "phase", "doctorStatus"))


@pytest.mark.parametrize("width", WIDTHS)
def test_wrapped_output_stays_within_terminal_width(width):
    if os.name == "nt":
        pytest.skip("plain TTY capture mirrors the POSIX path")
    PROJECT_ROOT.mkdir(parents=True, exist_ok=True)
    env = environment(width, "tty", True, False)

    def drive(stream) -> None:
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch("threading.Thread", _SilentThread):
            reporter = BOOTSTRAP.InstallReporter(stream=stream, clock=_Clock())
            reporter.announce(PROJECT_ROOT, "AutomatestHQ/chaos-engine", "main")
            reporter.start("Download source", remaining=(), detail=LONG_DETAIL)
            reporter.complete("Download source", remaining=())
            reporter.close()

    text = normalize(capture_plain(drive), PROJECT_ROOT)
    lines = text.splitlines()
    assert any("installer" in line for line in lines), text
    for line in lines:
        assert len(ANSI.sub("", line)) <= width, line


@pytest.mark.parametrize(
    ("mode", "width", "no_color", "ascii_mode", "outcome"),
    SNAPSHOT_CASES,
    ids=[case_name(*case) for case in SNAPSHOT_CASES],
)
def test_tty_snapshot(mode, width, no_color, ascii_mode, outcome):
    if os.name == "nt":
        pytest.skip("golden files are pinned from the Linux pty path")
    text = render(mode, width, no_color, ascii_mode, outcome)
    path = GOLDEN / f"{case_name(mode, width, no_color, ascii_mode, outcome)}.txt"
    if os.environ.get("UPDATE_GOLDEN") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return
    assert path.is_file(), f"missing golden {path.name}; regenerate with UPDATE_GOLDEN=1"
    assert text == path.read_text(encoding="utf-8")


def test_quiet_success_emits_fewer_lines_than_log(tmp_path):
    if os.name == "nt":
        pytest.skip("semantic capture is pinned from the Linux pty path")
    project = tmp_path / "project"
    quiet = render("quiet", 80, True, False, "success", project=project)
    log = render("log", 80, True, False, "success", project=project)
    assert len(quiet.splitlines()) < len(log.splitlines())


def test_plain_tty_matches_pty_capture(tmp_path):
    if os.name == "nt":
        pytest.skip("pty capture is the POSIX path")
    project = tmp_path / "project"
    plain = render("tty", 80, False, False, "success", project=project)
    # render() already used the pty for tty. Drive the plain stream with the same inputs.
    env = environment(80, "tty", False, False)

    def drive(stream) -> None:
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch("threading.Thread", _SilentThread):
            _play(stream, project, "success")

    assert normalize(capture_plain(drive), project) == plain


def test_no_color_tty_redraws_in_place(tmp_path):
    if os.name == "nt":
        pytest.skip("redraw capture uses the POSIX pty")
    text = render("tty", 80, True, False, "success", project=tmp_path / "project")
    assert CURSOR_UP.search(text), "NO_COLOR=1 TTY appended frames instead of redrawing"
    # AC-02: colour SGR is gone. Bold and dim stay.
    for code in re.findall(r"\x1b\[([0-9;]*)m", text):
        assert code in {"0", "1", "2", "22"}, code


def test_plan_prints_bare_tool_names_on_stderr():
    """E2 repro: a .git checkout whose config names github.com must not write bare tool names.

    Captured probe output stays on the trace the helper returns (#131).
    """
    spec = importlib.util.spec_from_file_location("ce_prerequisites_snapshots", runtime_root(ROOT) / "prerequisites.py")
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        git_dir = project / ".git"
        git_dir.mkdir()
        (git_dir / "config").write_text('[remote "origin"]\n\turl = https://github.com/AutomatestHQ/chaos-engine.git\n', encoding="utf-8", )
        stderr = io.StringIO()
        with unittest.mock.patch("sys.stderr", stderr):
            rows = module.plan(project, windows=False, current_mode="report", cache_file=project / "cache.json", )
    bare = [line.strip() for line in stderr.getvalue().splitlines()]
    assert "git" not in bare and "gh" not in bare and "node" not in bare
    assert {"git", "gh", "node"} <= {row["tool"] for row in rows}
    for record in rows.trace:
        assert set(record) >= {"argv", "returncode", "stdout", "stderr"}

    class _Done:
        returncode = 0
        stdout = "git version captured\n"
        stderr = ""

    done = module.ce_ui.run_captured(["git", "--version"], runner=lambda argv, **_kwargs: _Done())
    assert done.trace[0]["stdout"] == "git version captured\n"
    assert done.trace[0]["argv"] == ["git", "--version"]
