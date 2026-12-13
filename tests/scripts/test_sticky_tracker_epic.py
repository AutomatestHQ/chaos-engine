"""Sticky tracker: sentinel ownership, pane backends, pane_mode, TUI."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from runtime.repo_layout import runtime_root  # noqa: E402

sys.path.insert(0, str(runtime_root(ROOT)))

import install_options  # noqa: E402
import plan_cli  # noqa: E402
import plan_pane  # noqa: E402
import plan_render  # noqa: E402


def _env(**extra: str) -> dict[str, str]:
    base = {"TERM": "xterm", "CHAOS_ENGINE_STICKY_CHECKLIST": "1", "CHAOS_ENGINE_PLAN_AUTO_PANE": "1", }
    base.update(extra)
    return base


def _plan() -> dict:
    return {"explanation": "Ship pane", "steps": [{"id": "a", "title": "open", "status": "done"}, {"id": "b", "title": "watch", "status": "in_progress", "activeText": "watching"}, ], }


def test_watch_latest_owns_sentinel_then_clears(tmp_path, monkeypatch):
    seen: dict = {}

    def on_wait():
        seen.update(plan_pane.read_sentinel(tmp_path))

    monkeypatch.setattr(plan_cli.plan_model, "load", lambda _task: None)
    code = plan_cli.watch_task("", latest=True, sentinel_key="alpha", project=tmp_path, max_loops=1, sleep=lambda _seconds: None, on_wait=on_wait, out=sys.stdout, )
    assert code == 0
    assert seen["key"] == "alpha"
    assert seen["pid"] == os.getpid()
    assert not plan_pane.sentinel_path(tmp_path).exists()


def test_clear_skips_foreign_pid(tmp_path):
    path = plan_pane.sentinel_path(tmp_path)
    plan_pane._atomic(path, {"key": "k", "pid": 1, "project": str(tmp_path)})
    assert plan_pane.clear_watch_sentinel(tmp_path) is False
    assert json.loads(path.read_text(encoding="utf-8"))["pid"] == 1


def test_native_and_desktop_backends(tmp_path, monkeypatch):
    calls: list[list[str]] = []

    def which(name: str):
        return f"/usr/bin/{name}"

    monkeypatch.setattr(plan_pane.shutil, "which", which)
    monkeypatch.setattr(plan_pane.subprocess, "run", lambda argv, **_k: calls.append(list(argv)) or None)
    monkeypatch.setattr(plan_pane, "_popen", lambda argv, **_k: calls.append(list(argv)) or "launched")

    cases = (({"TMUX": "1", "TMUX_PANE": "%1"}, "tmux"), ({"ZELLIJ": "1", "ZELLIJ_SESSION_NAME": "main"}, "zellij"), ({"KITTY_WINDOW_ID": "9"}, "kitty"), ({"WEZTERM_PANE": "1"}, "wezterm"), )
    for extra, binary in cases:
        calls.clear()
        root = tmp_path / binary
        result = plan_pane.maybe_launch_watch_pane(root, env=_env(**extra))
        assert result == "launched"
        assert calls[0][0] == binary

    calls.clear()
    monkeypatch.setattr(plan_pane, "_windows", lambda: True)
    result = plan_pane.maybe_launch_watch_pane(tmp_path / "wt", env=_env(WT_SESSION="1"))
    assert result == "launched"
    assert calls[0][0] == "wt"

    calls.clear()
    monkeypatch.setattr(plan_pane, "_windows", lambda: False)
    assert plan_pane.maybe_launch_watch_pane(tmp_path / "desk", env=_env(DISPLAY=":1")) == "no-multiplexer"
    assert plan_pane.maybe_launch_watch_pane(tmp_path / "dwin", env=_env(DISPLAY=":1", CHAOS_ENGINE_PLAN_PANE_MODE="window")) == "launched"
    assert calls[0][0] == "gnome-terminal"


def test_pane_mode_split_window_off_and_ide(tmp_path, monkeypatch):
    popped: list[list[str]] = []
    monkeypatch.setattr(plan_pane.shutil, "which", lambda name: "/usr/bin/gnome-terminal" if name == "gnome-terminal" else None)
    monkeypatch.setattr(plan_pane, "_popen", lambda argv, **_k: popped.append(list(argv)) or "launched")
    monkeypatch.setattr(plan_pane.subprocess, "run", lambda argv, **_k: None)

    split = plan_pane.maybe_launch_watch_pane(tmp_path / "split", env=_env(DISPLAY=":1", CHAOS_ENGINE_PLAN_PANE_MODE="split-only"), )
    assert split == "no-multiplexer"
    assert popped == []

    window = plan_pane.maybe_launch_watch_pane(tmp_path / "win", env=_env(TMUX="1", TMUX_PANE="%1", DISPLAY=":1", CHAOS_ENGINE_PLAN_PANE_MODE="window"), )
    assert window == "launched"
    assert popped[0][0] == "gnome-terminal"

    off = plan_pane.maybe_launch_watch_pane(tmp_path / "off", env=_env(CHAOS_ENGINE_PLAN_PANE_MODE="off"), )
    assert off == "disabled"

    ide = plan_pane.maybe_launch_watch_pane(tmp_path / "ide", env=_env(DISPLAY=":1", TERM_PROGRAM="vscode"), )
    assert ide == "no-multiplexer"

    headless = plan_pane.maybe_launch_watch_pane(tmp_path / "head", env=_env())
    assert headless == "no-multiplexer"


def test_launch_lock_blocks_second_spawn(tmp_path, monkeypatch):
    monkeypatch.setattr(plan_pane.shutil, "which", lambda name: "/usr/bin/tmux" if name == "tmux" else None)
    monkeypatch.setattr(plan_pane.subprocess, "run", lambda argv, **_k: None)
    env = _env(TMUX="1", TMUX_PANE="%1")
    assert plan_pane.maybe_launch_watch_pane(tmp_path, env=env) == "launched"
    assert plan_pane.maybe_launch_watch_pane(tmp_path, env=env) == "already-running"


def test_render_tui_box_progress_elapsed_ascii_clamp():
    plan = _plan()
    uni = plan_render.render_tui(plan, plan_render.fixed_caps(unicode=True, width=40), elapsed_seconds=65)
    assert uni.splitlines()[0].startswith("┌")
    assert "█" in uni
    assert "01:05" in uni
    assert "◉" in uni
    assert all(len(line) <= 40 for line in uni.splitlines())
    ascii_frame = plan_render.render_tui(plan, plan_render.fixed_caps(unicode=False, width=24), elapsed_seconds=0)
    assert ascii_frame.splitlines()[0].startswith("+")
    assert "[>]" in ascii_frame
    assert "#" in ascii_frame
    assert all(len(line) <= 24 for line in ascii_frame.splitlines())


def test_pane_mode_catalog_and_cli(tmp_path, monkeypatch):
    row = install_options.BY_KEY["plan.pane_mode"]
    assert row.default == "auto"
    assert row.choices == ("auto", "bottom", "split-only", "window", "off")
    assert install_options.BY_KEY["plan.pane_position"].choices == ("bottom", "top", "right", "left")
    assert install_options.BY_KEY["plan.pane_rows"].default == 10 and install_options.BY_KEY["plan.pane_size"].default == 0
    assert row.env == ("CHAOS_ENGINE_PLAN_PANE_MODE",)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CI", "1")
    assert plan_cli.main(["pane", "status"]) == 0
    assert plan_cli.main(["pane", "open"]) == 0
    assert plan_cli.main(["pane", "close"]) == 0


def test_render_tui_rich_ansi_and_no_color(monkeypatch):
    import io
    import os
    import re

    class _TtyStream(io.StringIO):
        encoding = "utf-8"

        def isatty(self) -> bool:
            return True

    monkeypatch.setenv("COLORTERM", "truecolor")
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(plan_render.ce_ui.shutil, "get_terminal_size", lambda fallback=(80, 24): os.terminal_size((68, 24)))
    caps_color = plan_render.caps_for(_TtyStream())
    assert caps_color.color != ""
    assert caps_color.width == 68

    monkeypatch.setenv("NO_COLOR", "1")
    caps_plain = plan_render.caps_for(_TtyStream())
    assert caps_plain.color == ""

    plan = {
        "task": "demo-task",
        "explanation": "Short summary",
        "steps": [
            {"id": "s1", "title": "Completed setup step", "status": "done"},
            {"id": "s2", "title": "Implement extremely verbose step title that definitely overflows narrow pane boxes cleanly", "status": "in_progress", "activeText": "Running unit suite now", },
            {"id": "s3", "title": "Failing step", "status": "failed", "note": "boom assertion failed"},
        ],
    }
    rich = plan_render.render_tui(plan, caps_color, elapsed_seconds=75)
    rich_lines = rich.splitlines()
    stripped = [re.sub(r"\x1b\[[0-9;]*m", "", line) for line in rich_lines]
    assert stripped[0].startswith("╭") and stripped[0].endswith("╮")
    assert "ChaosEngine Plan · demo-task" in stripped[0]
    assert stripped[-1].startswith("╰") and stripped[-1].endswith("╯")
    assert "\x1b[" in rich
    assert "33%" in rich and "Active: 1" in rich and "Failed: 1" in rich and "01:15" in rich
    assert "[1]" in rich and "[2]" in rich and "[3]" in rich
    assert "↳ Running unit suite now (01:15)" in "\n".join(stripped)
    assert "↳ boom assertion failed" in "\n".join(stripped)
    assert "Reopen: ce-plan" in "\n".join(stripped)
    assert "Ctrl+C to close" in "\n".join(stripped)
    assert all(len(line) <= 68 for line in stripped)
    # #695 v2 wraps verbose step titles cleanly across multiple lines without ellipsis truncation
    assert "cleanly" in "\n".join(stripped)

    plain = plan_render.render_tui(plan, caps_plain, elapsed_seconds=75)
    plain_lines = plain.splitlines()
    assert "\x1b[" not in plain
    assert plain_lines[0].startswith("┌")
    assert "cleanly" in plain
    assert all(len(line) <= 68 for line in plain_lines)


def test_pane_geometry_68x24_and_native_widths(tmp_path, monkeypatch):
    popped: list[list[str]] = []
    ran: list[list[str]] = []
    monkeypatch.setattr(plan_pane.subprocess, "Popen", lambda argv, **_k: popped.append(list(argv)))
    monkeypatch.setattr(plan_pane.subprocess, "run", lambda argv, **_k: ran.append(list(argv)))

    monkeypatch.setattr(plan_pane.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "gnome-terminal" else None)
    assert plan_pane.maybe_launch_watch_pane(tmp_path / "win", env=_env(DISPLAY=":1", CHAOS_ENGINE_PLAN_PANE_MODE="window")) == "launched"
    assert any(arg.startswith("--geometry=96x") for arg in popped[0])
    assert "--hide-menubar" in popped[0]

    monkeypatch.setattr(plan_pane.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "tmux" else None)
    assert plan_pane.maybe_launch_watch_pane(tmp_path / "tmux", env=_env(TMUX="1", TMUX_PANE="%1")) == "launched"
    assert ran[0][2:5] == ["-v", "-l", "10"]

    popped.clear()
    monkeypatch.setattr(plan_pane, "_windows", lambda: True)
    monkeypatch.setattr(plan_pane.shutil, "which", lambda name: f"C:/bin/{name}.exe" if name == "wt" else None)
    assert plan_pane.maybe_launch_watch_pane(tmp_path / "wt", env=_env(WT_SESSION="1")) == "launched"
    assert "-H" in popped[0] and popped[0][popped[0].index("-s") + 1] == "0.28"


def test_watch_task_uses_caps_for_on_tty_and_fast_mtime_sleep(tmp_path, monkeypatch):
    import io

    plan_model = plan_cli.plan_model
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    plan_model.save(
        {
            "schema": plan_model.SCHEMA,
            "task": "tty-job",
            "goal": "G",
            "explanation": "E",
            "revision": 1,
            "approval": {"required": False, "state": "approved", "revision": 1, "by": "", "at": "", "ref": "", "comments": []},
            "steps": [{"id": "s1", "title": "First", "status": "in_progress"}],
            "walkthrough": None,
        }
    )
    called = {"caps_for": False}
    real_caps_for = plan_render.caps_for

    def spy_caps_for(stream=None):
        called["caps_for"] = True
        return real_caps_for(stream)

    monkeypatch.setattr(plan_render, "caps_for", spy_caps_for)
    buf = io.StringIO()
    code = plan_cli.watch_task("tty-job", is_tty=True, poll_s=1.0, sleep=lambda _d: None, out=buf, max_loops=0)
    assert code == 0
    assert called["caps_for"] is True
    rendered = buf.getvalue()
    assert "\033[?2026h" in rendered and "\033[?2026l" in rendered

    slept: list[float] = []
    calls = {"n": 0}

    def fake_sleep(delay: float) -> None:
        slept.append(delay)
        calls["n"] += 1
        if calls["n"] == 1:
            plan_model.on_checkpoint("tty-job", "s1", status="done", now=5)

    monkeypatch.setattr(plan_cli.time, "sleep", fake_sleep)
    plan_cli._sleep_watch(2.0, current="tty-job", latest=False, is_tty=True, sleep=plan_cli.time.sleep)
    assert slept == [0.5]


def test_four_edge_splits_resize_move_and_shell_init(tmp_path, monkeypatch):
    ran: list[list[str]] = []
    monkeypatch.setattr(plan_pane.shutil, "which", lambda n: f"/usr/bin/{n}" if n in {"tmux", "zellij", "kitty", "wezterm"} else None)
    monkeypatch.setattr(plan_pane.subprocess, "run", lambda argv, **_k: ran.append(list(argv)))
    for i, (ed, exp) in enumerate((("bottom", ["-v", "-l", "10"]), ("top", ["-v", "-b", "-l", "10"]), ("right", ["-h", "-l", "40"]), ("left", ["-h", "-b", "-l", "40"]))):
        ran.clear()
        assert plan_pane.maybe_launch_watch_pane(tmp_path / f"t{i}", env=_env(TMUX="1", TMUX_PANE="%1", CHAOS_ENGINE_PLAN_PANE_POSITION=ed)) == "launched"
        assert ran[0][2 : 2 + len(exp)] == exp
    env = _env(TMUX="1", TMUX_PANE="%7")
    plan_pane._atomic(plan_pane.sentinel_path(tmp_path), {"key": "tmux:%7", "pid": os.getpid(), "position": "bottom", "size": 10, "pane_id": "%9"})
    assert plan_pane.resize_watch_pane(tmp_path, "+4", env=env) == "resized:14" and ran[-1] == ["tmux", "resize-pane", "-t", "%9", "-U", "4"]
    assert plan_pane.move_watch_pane(tmp_path, "cycle", env=env) == "moved:right"
    for h in ("agy", "claude", "codex", "grok", "gemini", "opencode"):
        assert f"{h}()" in plan_pane.shell_init_script("zsh") and f"function {h}" in plan_pane.shell_init_script("pwsh")


def test_multitab_session_isolation_across_terminals_and_todo_mirroring(tmp_path, monkeypatch):
    import importlib.util
    from runtime.repo_layout import hooks_root

    def _load_hook(rel: str, mod_name: str):
        p = hooks_root(ROOT) / rel
        spec = importlib.util.spec_from_file_location(mod_name, p)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)
        return mod

    guard = _load_hook("guard.py", "ce_multitab_guard")
    kernel = _load_hook("kernel.py", "ce_multitab_kernel")
    plan_model = plan_cli.plan_model
    import plan_autoseed

    for idx, (tab1_key, tab2_key) in enumerate(
        (
            ("tmux:%1", "tmux:%2"),
            ("wt:guid-1", "wt:guid-2"),
            ("mux:101", "mux:202"),
            ("tty:/dev/pts/1", "tty:/dev/pts/2"),
        )
    ):
        proj = tmp_path / f"ws-{idx}"
        tasks = proj / ".chaos-engine-state" / "tasks"
        tasks.mkdir(parents=True)
        (proj / ".chaos-engine").mkdir(exist_ok=True)
        monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tasks))
        monkeypatch.delenv("CHAOS_ENGINE_PLAN_TASK", raising=False)

        # Tab 1 starts session and binds a 4-step plan at 25% (1/4 done).
        monkeypatch.setenv("CHAOS_ENGINE_PLAN_TERMINAL_KEY", tab1_key)
        guard._clear_stale_session_plan(proj, f"tab1-sid-{idx}")
        t1_steps = [
            plan_model.blank_step("s1", "Create worktree", "done"),
            plan_model.blank_step("s2", "Regenerate indexes", "in_progress"),
            plan_model.blank_step("s3", "Push draft PR", "pending"),
            plan_model.blank_step("s4", "Verify CI and merge", "pending"),
        ]
        t1_task = f"mega-tab1-{idx}"
        plan_model.save(plan_model.fresh_plan(t1_task, t1_steps, goal="Tab 1 Mega PR", now=10.0))
        plan_model.bind_active_task(t1_task, session_id=f"tab1-sid-{idx}", root=proj)
        assert plan_cli.latest_active_task(root=proj, terminal_key=tab1_key) == t1_task

        # Tab 2 opens in the same workspace and runs SessionStart (_clear_stale_session_plan).
        monkeypatch.setenv("CHAOS_ENGINE_PLAN_TERMINAL_KEY", tab2_key)
        guard._clear_stale_session_plan(proj, f"tab2-sid-{idx}")

        # Tab 1 MUST keep its 25% active plan and top-level active-checklist.md must NOT be wiped!
        assert plan_cli.latest_active_task(root=proj, terminal_key=tab1_key) == t1_task
        assert plan_model.progress(plan_model.load(t1_task)) == (1, 4)
        top_checklist = (proj / ".chaos-engine-state" / "active-checklist.md").read_text(encoding="utf-8")
        assert "Tab 1 Mega PR (1/4)" in top_checklist

        # Tab 2 sees Ready (None) scoped to tab2-sid.
        assert plan_cli.latest_active_task(root=proj, terminal_key=tab2_key) is None
        tab2_sess = plan_model.read_active_session(root=proj, terminal_key=tab2_key)
        assert tab2_sess is not None and tab2_sess["sessionId"] == f"tab2-sid-{idx}" and tab2_sess["task"] == ""

        # Concurrent TodoWrite / set_plan mirroring across Tab 1 and Tab 2 never overwrites each other.
        monkeypatch.setenv("CHAOS_ENGINE_PLAN_TERMINAL_KEY", tab2_key)
        assert kernel.mirror_todo_tool(
            "set_plan",
            {"steps": [{"title": "Tab2 step A", "status": "in_progress"}, {"title": "Tab2 step B", "status": "pending"}, {"title": "Tab2 step C", "status": "pending"}]},
            session_id=f"tab2-sid-{idx}",
        ) is True
        t2_bound = plan_cli.latest_active_task(root=proj, terminal_key=tab2_key)
        assert t2_bound == f"session-tab2-sid-{idx}"[:21]
        assert plan_cli.latest_active_task(root=proj, terminal_key=tab1_key) == t1_task
        assert [s["title"] for s in plan_model.load(t1_task)["steps"]][:2] == ["Create worktree", "Regenerate indexes"]
        assert [s["title"] for s in plan_model.load(t2_bound)["steps"]] == ["Tab2 step A", "Tab2 step B", "Tab2 step C"]
        assert plan_autoseed.resolve_active_plan(proj, session_id=f"tab1-sid-{idx}") == t1_task
        assert plan_autoseed.resolve_active_plan(proj, session_id=f"tab2-sid-{idx}") == t2_bound


def test_cross_os_terminal_keys_sentinels_and_spawning_matrix(tmp_path, monkeypatch):
    import importlib.util
    import types

    # 1. Terminal key matrix across Linux, macOS, and Windows.
    assert plan_pane.resolve_terminal_key({"CHAOS_ENGINE_PLAN_TERMINAL_KEY": "custom:99", "TMUX": "1"}) == "custom:99"
    assert plan_pane.resolve_terminal_key({"CHAOS_ENGINE_PLAN_MUX": "m1", "TMUX": "1"}) == "mux:m1"
    assert plan_pane.resolve_terminal_key({"TMUX": "1", "TMUX_PANE": "%1"}) == "tmux:%1"
    assert plan_pane.resolve_terminal_key({"TMUX": "/tmp/tmux-1000/default,55,0", "TMUX_PANE": "%3"}) == "tmux:%3"
    assert plan_pane.resolve_terminal_key({"TMUX": "/tmp/tmux-1000/work,55,0", "TMUX_PANE": "%0"}) == "tmux:work:%0"
    assert plan_pane.resolve_terminal_key({"ZELLIJ": "1", "ZELLIJ_SESSION_NAME": "dev", "ZELLIJ_PANE_ID": "4"}) == "zellij:dev:4"
    assert plan_pane.resolve_terminal_key({"KITTY_WINDOW_ID": "12"}) == "kitty:12"
    assert plan_pane.resolve_terminal_key({"WEZTERM_PANE": "7"}) == "wezterm:7"
    assert plan_pane.resolve_terminal_key({"WT_SESSION": "guid-win-1"}) == "wt:guid-win-1"
    assert plan_pane.resolve_terminal_key({"TERM_SESSION_ID": "apple-123"}) == "apple-term:apple-123"
    assert plan_pane.resolve_terminal_key({"KONSOLE_DBUS_SERVICE": "org.kde.konsole-9", "KONSOLE_DBUS_SESSION": "/Sessions/2"}) == "konsole:org.kde.konsole-9:/Sessions/2"
    assert plan_pane.resolve_terminal_key({"TILIX_ID": "tlx-5"}) == "tilix:tlx-5"

    # 2. Synthetic Linux /proc ancestry TTY walk when direct stdin/stdout are pipes.
    fake_proc = tmp_path / "proc"
    cur_pid = os.getpid()
    parent_pid = 424242
    (fake_proc / str(cur_pid) / "fd").mkdir(parents=True)
    (fake_proc / str(parent_pid) / "fd").mkdir(parents=True)
    os.symlink("pipe:[111]", fake_proc / str(cur_pid) / "fd" / "0")
    (fake_proc / str(cur_pid) / "stat").write_text(f"{cur_pid} (python3.14) S {parent_pid} {parent_pid} {parent_pid} 0 -1\n", encoding="utf-8")
    os.symlink("/dev/pts/42", fake_proc / str(parent_pid) / "fd" / "0")
    (fake_proc / str(parent_pid) / "stat").write_text(f"{parent_pid} (bash) S 1 1 1 34858 -1\n", encoding="utf-8")
    assert plan_pane._discover_live_tty_key(proc_root=fake_proc) == "tty:/dev/pts/42"

    # 3. macOS iTerm2 multi-tab session UUID targeting in AppleScript.
    ran_cmds: list[list[str]] = []
    monkeypatch.setattr(plan_pane.sys, "platform", "darwin")
    monkeypatch.setattr(plan_pane, "_windows", lambda: False)
    monkeypatch.setattr(plan_pane.shutil, "which", lambda n: "/usr/bin/osascript" if n == "osascript" else f"/usr/bin/{n}")
    monkeypatch.setattr(plan_pane.subprocess, "run", lambda argv, **_k: ran_cmds.append(list(argv)))
    iterm_env = _env(TERM_PROGRAM="iTerm.app", ITERM_SESSION_ID="w0t2p0:ABC-UUID-999")
    assert plan_pane._window_key(iterm_env, tmp_path) == "iterm:w0t2p0:ABC-UUID-999"
    assert plan_pane._spawn_native(["python3", "tool.py", "plan", "watch", "--latest"], iterm_env) == "launched"
    assert ran_cmds[-1][0] == "osascript" and 'unique ID of s is "ABC-UUID-999"' in ran_cmds[-1][2]

    # 4. WezTerm --pane-id and Kitty --match=id:<id> targeting.
    ran_cmds.clear()
    monkeypatch.setattr(plan_pane.sys, "platform", "linux")
    assert plan_pane._spawn_native(["python3", "tool.py"], _env(WEZTERM_PANE="7")) == "launched"
    assert ran_cmds[-1][:5] == ["wezterm", "cli", "split-pane", "--pane-id", "7"]
    assert plan_pane._spawn_native(["python3", "tool.py"], _env(KITTY_WINDOW_ID="9", KITTY_LISTEN_ON="unix:/tmp/k")) == "launched"
    assert "--to" in ran_cmds[-1] and "--match=id:9" in ran_cmds[-1]

    # 5. Windows WT multi-tab independent sentinels + non-WT companion window fallback + Console HWND + doctor count.
    popped: list[list[str]] = []
    monkeypatch.setattr(plan_pane, "_windows", lambda: True)
    monkeypatch.setattr(plan_pane, "_popen", lambda argv, **_k: popped.append(list(argv)) or "launched")
    monkeypatch.setattr(plan_pane.shutil, "which", lambda n: "C:/Windows/wt.exe" if n == "wt" else None)

    ws_wt = tmp_path / "win-wt"
    ws_wt.mkdir()
    assert plan_pane.maybe_launch_watch_pane(ws_wt, env=_env(WT_SESSION="tab-guid-1")) == "launched"
    assert plan_pane.maybe_launch_watch_pane(ws_wt, env=_env(WT_SESSION="tab-guid-1")) == "already-running"
    assert plan_pane.maybe_launch_watch_pane(ws_wt, env=_env(WT_SESSION="tab-guid-2")) == "launched"
    assert len(popped) == 2

    # Simulate two live watcher PIDs across Tab 1 and Tab 2 and verify doctor + scoped close.
    plan_pane.write_watch_sentinel(ws_wt, "wt:tab-guid-1")
    s1 = plan_pane.scoped_sentinel_path(ws_wt, "wt:tab-guid-1")
    s2 = plan_pane.scoped_sentinel_path(ws_wt, "wt:tab-guid-2")
    plan_pane._atomic(s1, {**plan_pane._read(s1), "pid": os.getpid()})
    plan_pane._atomic(s2, {"key": "wt:tab-guid-2", "pid": os.getppid(), "heartbeatAt": plan_pane.time.time(), "project": str(ws_wt), "position": "bottom"})
    assert len(plan_pane.live_watchers(ws_wt)) == 2

    spec = importlib.util.spec_from_file_location("ce_inst_doc_test", ROOT / "installer" / "install.py")
    if spec and spec.loader and (ROOT / "installer" / "install.py").is_file():
        inst_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(inst_mod)
        doc_res: dict = {"status": "healthy", "components": {}}
        inst_mod.attach_plan_tracker_doctor(doc_res, ws_wt)
        assert "running (2 panes)" in doc_res["components"]["plan-tracker"]["detail"]

    # Closing Tab 2's sentinel leaves Tab 1's sentinel alive and restores legacy plan-pane.json to Tab 1.
    monkeypatch.setattr(plan_pane.proc_utils, "terminate_process", lambda *_a, **_k: None)
    assert plan_pane.close_watch(ws_wt, key="wt:tab-guid-2") == "closed"
    assert not s2.exists() and s1.is_file()
    assert plan_pane.read_sentinel(ws_wt).get("key") == "wt:tab-guid-1"

    # Non-WT Windows console (plain PowerShell / cmd.exe): cli_open_or_pane falls back to companion window.
    popped.clear()
    ws_ps = tmp_path / "win-ps"
    ws_ps.mkdir()
    monkeypatch.chdir(ws_ps)
    monkeypatch.delenv("WT_SESSION", raising=False)
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("CHAOS_ENGINE_PLAN_TERMINAL_KEY", raising=False)
    monkeypatch.setattr(plan_pane.shutil, "which", lambda _n: None)
    fake_ctypes = types.SimpleNamespace(windll=types.SimpleNamespace(kernel32=types.SimpleNamespace(GetConsoleWindow=lambda: 0x1A2B3C)))
    monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)
    assert plan_pane._discover_live_tty_key() == f"conhwnd:{0x1A2B3C}"
    assert plan_pane.cli_open_or_pane(["open"], "usage\n", lambda *_a, **_k: 0) == 0
    assert popped and popped[0][:5] == ["cmd", "/d", "/c", "start", "ChaosEngine Plan"]


def test_adversarial_headless_hook_concurrency_pid_recycling_and_shim_quoting(tmp_path, monkeypatch):
    import importlib.util
    import threading
    from runtime import proc_utils
    from runtime.repo_layout import hooks_root

    def _load_hook(rel: str, mod_name: str):
        p = hooks_root(ROOT) / rel
        spec = importlib.util.spec_from_file_location(mod_name, p)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)
        return mod

    guard = _load_hook("guard.py", "ce_adv_guard")
    plan_model = plan_cli.plan_model

    # 1. Tab A + Tab B + headless/no-TTY background hook (tkey == '') isolation.
    proj = tmp_path / "ws-headless"
    tasks = proj / ".chaos-engine-state" / "tasks"
    tasks.mkdir(parents=True)
    (proj / ".chaos-engine").mkdir()
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tasks))
    monkeypatch.delenv("CHAOS_ENGINE_PLAN_TASK", raising=False)

    monkeypatch.setenv("CHAOS_ENGINE_PLAN_TERMINAL_KEY", "tmux:%1")
    guard._clear_stale_session_plan(proj, "sid-tab-a")
    plan_model.save(
        plan_model.fresh_plan(
            "session",
            [plan_model.blank_step("s1", "Tab A step 1", "done"), plan_model.blank_step("s2", "Tab A step 2", "in_progress")],
            goal="Tab A Live Session",
        )
    )
    plan_model.bind_active_task("session", session_id="sid-tab-a", terminal_key="tmux:%1", root=proj)

    monkeypatch.setenv("CHAOS_ENGINE_PLAN_TERMINAL_KEY", "wt:guid-b")
    guard._clear_stale_session_plan(proj, "sid-tab-b")

    # Headless background hook (no TTY -> current_terminal_key == "") runs SessionStart!
    monkeypatch.delenv("CHAOS_ENGINE_PLAN_TERMINAL_KEY", raising=False)
    monkeypatch.setattr(plan_model, "current_terminal_key", lambda *_a, **_k: "")
    guard._clear_stale_session_plan(proj, "sid-headless-bg")

    # Tab A's session.plan.json, .active-session.json, and active-checklist.md MUST remain intact!
    assert plan_model.plan_path("session").is_file()
    assert plan_cli.latest_active_task(root=proj, terminal_key="tmux:%1") == "session"
    assert "Tab A Live Session (1/2)" in (proj / ".chaos-engine-state" / "active-checklist.md").read_text(encoding="utf-8")
    # Anonymous unscoped headless caller (sid='', tkey='') across 2 active tabs must NOT hijack Tab A!
    assert plan_model.read_active_session(root=proj, session_id="", terminal_key="") is None

    # 2. 16-thread concurrent atomic_io & sentinel stress test (zero FileNotFoundError / JSON corruption).
    errs: list[BaseException] = []

    def _hammer(tid: int) -> None:
        try:
            for j in range(12):
                plan_model.bind_active_task("session", session_id=f"sid-th-{tid % 4}", terminal_key=f"tmux:%{tid % 3 + 1}", root=proj)
                plan_pane._atomic(plan_pane.sentinel_path(proj), {"key": f"tmux:%{tid % 3 + 1}", "pid": os.getpid(), "seq": j})
        except BaseException as exc:
            errs.append(exc)

    threads = [threading.Thread(target=_hammer, args=(i,)) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errs == []
    assert list(tasks.rglob("*.tmp")) == []

    # 3. Stale registry TTL pruning (>12h old dead tab record does not block checklist reset).
    stale_proj = tmp_path / "ws-stale"
    stale_tasks = stale_proj / ".chaos-engine-state" / "tasks"
    stale_tasks.mkdir(parents=True)
    (stale_proj / ".chaos-engine").mkdir()
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(stale_tasks))
    base_now = plan_pane.time.time() - plan_model.STALE_BINDING_SECONDS - 50.0
    plan_model.save(plan_model.fresh_plan("abandoned", [plan_model.blank_step("s1", "Old", "in_progress")], now=base_now))
    plan_model.bind_active_task("abandoned", session_id="old-sid", terminal_key="tmux:%99", root=stale_proj, now=base_now)
    plan_model.begin_session("new-sid", root=stale_proj, terminal_key="tmux:%2")
    assert not plan_model.has_foreign_terminal_binding(root=stale_proj, terminal_key="tmux:%2")

    # 4. Huge / negative / boolean PID safety + PID-recycling immunity in close_watch.
    for bad_pid in (2**40, 2**63, 2**32 + 4, -1, 0, True, False, "not-a-pid", None):
        assert proc_utils.pid_alive(bad_pid) is False
        assert proc_utils.terminate_process(bad_pid) is False

    killed: list[int] = []
    monkeypatch.setattr(plan_pane.proc_utils, "terminate_process", lambda pid, **_k: killed.append(int(pid)) or True)
    rec_ws = tmp_path / "ws-recycle"
    rec_ws.mkdir()
    # Stale heartbeat (hours old) -> recycled PID must NOT be terminated!
    s_stale = plan_pane.scoped_sentinel_path(rec_ws, "tmux:%88")
    plan_pane._atomic(s_stale, {"key": "tmux:%88", "pid": os.getppid(), "heartbeatAt": 1.0})
    assert plan_pane.close_watch(rec_ws, key="tmux:%88") == "closed"
    assert killed == []

    # Mismatched Linux proc_start token -> recycled PID must NOT be terminated even with fresh timestamp!
    if proc_utils.pid_start_token(os.getppid()):
        plan_pane._atomic(s_stale, {"key": "tmux:%88", "pid": os.getppid(), "heartbeatAt": plan_pane.time.time(), "proc_start": "proc:0"})
        assert plan_pane.close_watch(rec_ws, key="tmux:%88") == "closed"
        assert killed == []

    # 5. Windows ce-plan.ps1 apostrophe escaping + ce-plan.cmd delayed-expansion exit code & AppleScript control-char safety.
    apostrophe_home = tmp_path / "O'Connor & Co"
    monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(apostrophe_home))
    shims = plan_pane.install_ce_plan_shim(tmp_path / "win-shims", is_windows=True)
    cmd_txt = shims[0].read_text(encoding="utf-8")
    ps1_txt = shims[1].read_text(encoding="utf-8")
    assert "EnableDelayedExpansion" in cmd_txt and "!ERRORLEVEL!" in cmd_txt and 'set "_py="%%~P""' in cmd_txt
    assert "O''Connor & Co" in ps1_txt
    esc_apple = plan_pane._apple_escape('bad"quote\\slash\r\ninject')
    assert "\n" not in esc_apple and "\r" not in esc_apple and '\"' in esc_apple


def test_838_uuidv7_prefix_and_empty_sid_win_slug_isolation(tmp_path: Path, monkeypatch) -> None:
    from runtime import plan_model, plan_sticky

    tasks = tmp_path / "tasks"
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tasks))

    sid_a = "0194abcdef12-7000-8000-0000-000000000001"
    sid_b = "0194abcdef12-7000-8000-0000-000000000002"
    slug_a = plan_sticky.session_plan_slug(sid_a, root=ws)
    assert slug_a == "session-0194abcdef12"
    plan_model.save(plan_model.fresh_plan(slug_a, [plan_model.blank_step("s1", "A", "in_progress")], now=1.0))
    plan_model.bind_active_task(slug_a, session_id=sid_a, terminal_key="tmux:%1", root=ws)

    # Second concurrent UUIDv7 sharing first 12 chars disambiguates automatically instead of colliding!
    slug_b = plan_sticky.session_plan_slug(sid_b, root=ws)
    assert slug_b != slug_a and slug_b.startswith("session-0194abcdef12-")
    # First session keeps its original bound slug when calling session_plan_slug again
    assert plan_sticky.session_plan_slug(sid_a, root=ws) == slug_a

    # Existing <=12 char ID contract stays backward compatible
    assert plan_sticky.session_plan_slug("short-id") == "session-short-id"

    # Empty session_id isolates by terminal_key rather than colliding on shared fallback
    win1 = plan_sticky.session_plan_slug("", terminal_key="tmux:%1")
    win2 = plan_sticky.session_plan_slug("", terminal_key="tmux:%2")
    assert win1.startswith("win-") and win2.startswith("win-") and win1 != win2
    assert plan_sticky.session_plan_slug("", terminal_key="") == "session"
    assert plan_sticky.normalize_project_root(tmp_path / "does-not-exist").endswith("/does-not-exist")


def test_838_dead_pid_reap_headless_and_legacy_checklist_protection(tmp_path: Path, monkeypatch) -> None:
    from runtime import plan_model

    tasks = tmp_path / "tasks"
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tasks))
    monkeypatch.chdir(ws)

    plan_a = plan_model.fresh_plan("tab-a", [plan_model.blank_step("s1", "Alpha work", "in_progress")], now=1.0)
    plan_b = plan_model.fresh_plan("tab-b", [plan_model.blank_step("s1", "Beta work", "in_progress")], now=1.0)
    plan_model.save(plan_a)
    plan_model.bind_active_task("tab-a", session_id="sid-a", terminal_key="tmux:%1", root=ws)
    md_legacy = ws / ".chaos-engine-state" / "active-checklist.md"
    assert "Alpha work" in md_legacy.read_text(encoding="utf-8")

    # Single live foreign terminal triggers foreign_bound_tasks even headless (no terminal_key)
    assert plan_model.foreign_bound_tasks(root=ws, session_id="sid-b", terminal_key="")

    # Tab B saving its plan does NOT overwrite Tab A's active-checklist.md when Tab A holds a live foreign binding
    monkeypatch.setenv("TMUX", "1")
    monkeypatch.setenv("TMUX_PANE", "%2")
    plan_model.save(plan_b)
    assert "Alpha work" in md_legacy.read_text(encoding="utf-8")

    # Dead PID records for Tab A's process are immediately considered dead and pruned (even with fresh timestamps)
    tpath_a = plan_model.terminal_record_path("tmux:%1", root=ws)
    spath_a = plan_model.session_record_path("sid-a", root=ws)
    for fp in (tpath_a, spath_a):
        doc = json.loads(fp.read_text(encoding="utf-8"))
        doc["pid"] = 99999999
        fp.write_text(json.dumps(doc), encoding="utf-8")
    assert not plan_model.has_foreign_terminal_binding(root=ws, terminal_key="tmux:%2", session_id="sid-b")
    assert not tpath_a.exists()
    assert not spath_a.exists()


def test_838_pane_run_nonzero_and_resolved_memoization(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []

    def fake_run(argv, **_kw):
        calls.append(list(argv))
        return type("R", (), {"returncode": 1, "stdout": "warning banner not a pane id", "stderr": "err"})()

    monkeypatch.setattr(plan_pane.subprocess, "run", fake_run)
    assert plan_pane._run(["tmux", "split-window"]) == "failed"
    assert len(calls) == 1

    # maybe_launch_watch_pane calls _resolved at most once per invocation
    rcount = 0
    orig_resolved = plan_pane._resolved

    def counted_resolved(proj, env):
        nonlocal rcount
        rcount += 1
        return orig_resolved(proj, env)

    monkeypatch.setattr(plan_pane, "_resolved", counted_resolved)
    res = plan_pane.maybe_launch_watch_pane(tmp_path, env={"PATH": "", "TERM": "xterm-256color"})
    assert res in {"headless", "no-multiplexer"} and rcount <= 1


def test_838_ephemeral_cli_bind_survives_exit_and_resolved_identity_parses_tier(tmp_path: Path, monkeypatch) -> None:
    import subprocess as sp
    from runtime import plan_model, user_paths

    # 1. CHAOS_ENGINE_RESOLVED_IDENTITY strips tier prefix and rejects none:
    for k in user_paths.SESSION_ID_ENV_KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CHAOS_ENGINE_RESOLVED_IDENTITY", "T0:clean-sid-42")
    assert user_paths.resolve_env_session_id() == "clean-sid-42"
    monkeypatch.setenv("CHAOS_ENGINE_RESOLVED_IDENTITY", "none:")
    assert user_paths.resolve_env_session_id() == ""

    # 2. Ephemeral subprocess calling bind_active_task keeps binding alive after child exits
    tasks = tmp_path / "tasks"
    ws = tmp_path / "ws"
    ws.mkdir()
    plan = plan_model.fresh_plan("cli-sub", [plan_model.blank_step("s1", "Step 1", "in_progress")], now=1.0)
    env = {**os.environ, "CHAOS_ENGINE_TASKS_DIR": str(tasks)}
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tasks))
    plan_model.save(plan)
    code = (
        f"import sys; sys.path.insert(0, {str(runtime_root(ROOT))!r}); "
        f"from pathlib import Path; import plan_model; "
        f"plan_model.bind_active_task('cli-sub', session_id='sub-sid-1', terminal_key='tmux:%77', root=Path({str(ws)!r}))"
    )
    proc = sp.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    active = plan_model.read_active_session(root=ws, session_id="sub-sid-1", terminal_key="tmux:%77")
    assert active is not None and active.get("task") == "cli-sub"
