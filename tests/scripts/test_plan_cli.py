"""Plan CLI, approval gate, and pre-done evidence."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from runtime.repo_layout import runtime_root, tool_entry  # noqa: E402
sys.path.insert(0, str(runtime_root(ROOT)))

import plan_cli  # noqa: E402
import plan_gate  # noqa: E402
import plan_model  # noqa: E402
import plan_render  # noqa: E402
import pre_done_review  # noqa: E402
import tool  # noqa: E402


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def test_tool_registers_plan_and_state():
    assert tool.SCRIPT_TOOLS["plan"] == "plan_cli.py"
    assert tool.SCRIPT_TOOLS["state"] == "state_bundle.py"
    help_text = tool.tool_help_text()
    for line in ("tool.py plan new", "tool.py plan show", "tool.py plan approve", "tool.py plan step", "tool.py plan walkthrough", ):
        assert line in help_text


def test_no_network_and_no_sticky_comment():
    for name in ("plan_model.py", "plan_render.py", "plan_cli.py", "plan_gate.py"):
        text = (runtime_root(ROOT) / name).read_text(encoding="utf-8")
        assert "urllib" not in text
        assert "requests" not in text
        assert "gh api" not in text
        assert "<!-- ce-plan:" not in text
        assert "Mohab" not in text


def test_host_probe_is_skipped():
    probe = json.loads((ROOT / "tests" / "fixtures" / "plan" / "host-ui-probe.json").read_text(encoding="utf-8"))
    assert probe["captured"] is False
    assert probe["hosts"]
    assert {row["status"] for row in probe["hosts"]} == {"skipped"}


def test_checklist_import_and_exit_codes(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    markdown = tmp_path / "in.md"
    _write(markdown, "Fix login\n\n- [ ] Reproduce\n- [x] Patch\n")
    assert plan_cli.main([]) == 2
    assert plan_cli.main(["new", "login", "--from-md", str(markdown)]) == 0
    assert plan_cli.main(["new", "login", "--from-md", str(markdown)]) == 1
    plan = plan_model.load("login")
    assert plan is not None
    assert plan["explanation"] == "Fix login"
    assert [step["status"] for step in plan["steps"]] == ["pending", "done"]
    assert plan_cli.main(["gate", "login"]) == 0
    assert plan_cli.main(["show", "missing"]) == 6
    assert plan_cli.main(["gate", "missing"]) == 6
    before = plan_model.plan_path("login").read_bytes()
    assert plan_cli.main(["step", "login", "missing", "--status", "done"]) == 1
    assert plan_cli.main(["edit", "login", "--remove", "missing"]) == 1
    assert plan_model.plan_path("login").read_bytes() == before


def test_revision_approval_and_comments(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    markdown = tmp_path / "in.md"
    _write(markdown, "- [ ] One\n- [ ] Two\n- [ ] Three\n")
    assert plan_cli.main(["new", "fix", "--from-md", str(markdown), "--goal", "Ship"]) == 0
    assert plan_cli.main(["gate", "fix"]) == 4
    monkeypatch.delenv("CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL", raising=False)
    assert plan_gate.plan_approval_block("fix") is None
    assert plan_cli.main(["approve", "fix", "--ref", "chat", "--comment", "s2:use the same 404 body"]) == 0
    plan = plan_model.load("fix")
    assert plan["approval"]["state"] == "approved"
    assert plan["approval"]["comments"] == [{"step": "s2", "text": "use the same 404 body"}]
    assert "comment s2: use the same 404 body" in plan_render.resume_block(plan)
    revision = plan["revision"]
    assert plan_cli.main(["step", "fix", "s1", "--status", "in_progress"]) == 0
    assert plan_model.load("fix")["revision"] == revision
    assert plan_cli.main(["gate", "fix"]) == 0
    assert plan_cli.main(["edit", "fix", "--add", "Extra"]) == 0
    updated = plan_model.load("fix")
    assert updated["revision"] == revision + 1
    assert updated["approval"]["state"] == "awaiting"
    assert plan_cli.main(["gate", "fix"]) == 4
    assert plan_cli.main(["stop", "fix"]) == 0
    assert plan_cli.main(["gate", "fix"]) == 5
    capsys.readouterr()


def test_owner_code_and_approval_block(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    monkeypatch.setenv("CHAOS_ENGINE_ENFORCE_PLAN_APPROVAL", "1")
    markdown = tmp_path / "in.md"
    _write(markdown, "- [ ] One\n- [ ] Two\n- [ ] Three\n")
    assert plan_cli.main(["new", "fix", "--from-md", str(markdown)]) == 0
    denial = plan_gate.plan_approval_block("fix")
    assert denial is not None
    assert "plan approve" in denial
    assert plan_cli.main(["approve", "fix"]) == 1
    assert plan_cli.main(["approve", "fix", "--code", "NOPE"]) == 1
    assert plan_model.load("fix")["approval"]["state"] == "awaiting"
    assert plan_cli.main(["approve", "fix", "--request-code"]) == 0
    code = capsys.readouterr().out.split()[1]
    assert plan_cli.main(["approve", "fix", "--code", code]) == 0
    assert plan_gate.plan_approval_block("fix") is None
    assert plan_cli.main(["approve", "fix", "--code", code]) == 1
    expired = plan_gate.request_approval_code("fix", int(plan_model.load("fix")["revision"]), now=1_000, ttl=10)
    status, message = plan_gate.approve("fix", code=expired, now=5_000, environ=os.environ)
    assert status == 1
    assert "expired" in message


def test_done_without_evidence_fails_pre_done(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    source = tmp_path / "plan.json"
    source.write_text(json.dumps({"steps": [{"id": "s1", "title": "Check", "status": "pending", "verify": [{"kind": "test", "spec": "pytest"}], }]}), encoding="utf-8", )
    assert plan_cli.main(["new", "bare", "--from", str(source)]) == 0
    assert plan_cli.main(["step", "bare", "s1", "--status", "done"]) == 1
    assert plan_model.load("bare")["steps"][0]["status"] == "pending"
    forced = plan_model.load("bare")
    forced["steps"][0]["status"] = "done"
    forced["steps"][0]["note"] = ""
    forced["steps"][0]["evidence"] = []
    plan_model.save(forced)
    found = pre_done_review.mechanical_problems({"proof_required": False, "task": "bare"})
    assert any("done with verify and no evidence" in item for item in found)
    assert plan_cli.main(["step", "bare", "s1", "--status", "done", "--note", "no-evidence: fixture"]) == 0
    cleared = pre_done_review.mechanical_problems({"proof_required": False, "task": "bare"})
    assert not any("no evidence" in item for item in cleared)
    assert pre_done_review.mechanical_problems({"proof_required": False}) == []


def test_second_run_same_done_total_and_evidence(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "tasks"))
    monkeypatch.delenv("LINES", raising=False)
    monkeypatch.delenv("COLUMNS", raising=False)
    monkeypatch.chdir(tmp_path)
    log = tmp_path / "log.txt"
    _write(log, "ok\nexit: 0\n")
    markdown = tmp_path / "in.md"
    _write(markdown, "Fix login\n\n- [ ] Reproduce\n- [ ] Patch\n- [ ] Prove\n")
    assert plan_cli.main(["new", "fix", "--from-md", str(markdown), "--goal", "Fix login"]) == 0
    assert plan_cli.main(["approve", "fix", "--ref", "chat"]) == 0
    evidence = f"test:{log}"
    assert plan_cli.main(["step", "fix", "s1", "--status", "done", "--evidence", evidence]) == 0
    first_walk = tmp_path / "walk-1.md"
    second_walk = tmp_path / "walk-2.md"
    assert plan_cli.main(["walkthrough", "fix", "--out", str(first_walk)]) == 0

    def snapshot():
        assert plan_cli.main(["show", "fix", "--format", "json"]) == 0
        plan = json.loads(capsys.readouterr().out)
        done, total = plan_model.progress(plan)
        return done, total, [step.get("evidence") for step in plan["steps"]]

    first = snapshot()
    assert plan_cli.main(["step", "fix", "s1", "--status", "done", "--evidence", evidence]) == 0
    assert plan_cli.main(["walkthrough", "fix", "--out", str(second_walk)]) == 0
    second = snapshot()
    assert first == second
    assert first[0] == 1 and first[1] == 3
    assert first_walk.read_bytes() == second_walk.read_bytes()
    assert "exit 0" in first_walk.read_text(encoding="utf-8")


def test_pr_section_and_public_contract(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    markdown = tmp_path / "in.md"
    _write(markdown, "- [ ] Only\n")
    assert plan_cli.main(["new", "one", "--from-md", str(markdown), "--triage", "public-contract"]) == 0
    assert plan_cli.main(["gate", "one"]) == 4
    capsys.readouterr()
    assert plan_cli.main(["show", "one", "--format", "md", "--pr-section"]) == 0
    assert capsys.readouterr().out.startswith("## Plan\n")


def test_watch_reports_one_change(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    markdown = tmp_path / "in.md"
    _write(markdown, "- [ ] One\n")
    assert plan_cli.main(["new", "job", "--from-md", str(markdown)]) == 0
    sleeps: list[float] = []

    def on_wait() -> None:
        if not sleeps:
            plan_model.on_checkpoint("job", "s1", status="done", now=3)

    code = plan_cli.watch_task("job", is_tty=False, poll_s=1.0, sleep=lambda delay: sleeps.append(delay), on_wait=on_wait, max_loops=4, )
    assert code == 0
    assert sleeps and sleeps[0] <= 2
    output = capsys.readouterr().out
    assert "0/1 done" in output
    assert "s1 done 1/1 done" in output


def test_tool_py_plan_new_dispatches(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    markdown = tmp_path / "in.md"
    _write(markdown, "- [ ] One\n- [x] Two\n")
    env = os.environ.copy()
    env["CHAOS_ENGINE_TASKS_DIR"] = str(tmp_path)
    completed = subprocess.run([sys.executable, str(tool_entry(ROOT)), "plan", "new", "via-tool", "--from-md", str(markdown)], cwd=tmp_path, env=env, capture_output=True, text=True, check=False, )
    assert completed.returncode == 0, completed.stderr
    assert plan_model.load("via-tool")["explanation"] == ""
    assert [step["status"] for step in plan_model.load("via-tool")["steps"]] == ["pending", "done"]
    help_run = subprocess.run([sys.executable, str(tool_entry(ROOT)), "plan", "--help"], cwd=tmp_path, env=env, capture_output=True, text=True, check=False, )
    assert help_run.returncode == 0
    assert "tool.py plan approve" in help_run.stdout


def test_watch_alt_screen_and_reopen_ce_plan_recovery(tmp_path, monkeypatch):
    import io
    from runtime import plan_pane

    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "tasks"))
    markdown = tmp_path / "in.md"
    _write(markdown, "- [ ] Active work item\n")
    assert plan_cli.main(["new", "alt-test", "--from-md", str(markdown)]) == 0
    buf = io.StringIO()
    monkeypatch.setattr(plan_cli.shutil, "get_terminal_size", lambda fallback=(80, 24): os.terminal_size((96, 18)))
    rc = plan_cli.watch_task("alt-test", is_tty=True, caps=plan_cli.plan_render.fixed_caps(unicode=True, width=96, tty=True, color=""), out=buf, sleep=lambda _d: None, max_loops=1, project=tmp_path, )
    assert rc == 0
    out = buf.getvalue()
    assert out.startswith("\033[?1049h\033[?25l")
    assert out.endswith("\033[?25h\033[?1049l")
    assert "\033[2J" not in out
    assert "\033[?2026h\033[H" in out

    # Explicit reopen clears dead sentinel and bypasses _is_ide() suppression.
    sentinel = plan_pane.sentinel_path(tmp_path)
    sentinel.parent.mkdir(parents=True, exist_ok=True)
    sentinel.write_text(json.dumps({"key": "desktop::test", "pid": 999999, "heartbeatAt": 1.0}), encoding="utf-8")
    popped: list[list[str]] = []
    monkeypatch.setattr(plan_pane.subprocess, "Popen", lambda argv, **_k: popped.append(list(argv)))
    monkeypatch.setattr(plan_pane.shutil, "which", lambda n: "/usr/bin/xfce4-terminal" if n == "xfce4-terminal" else None)
    monkeypatch.setattr(plan_pane.proc_utils, "pid_alive", lambda _pid: False)
    res = plan_pane.reopen_watch_pane(tmp_path, env={"DISPLAY": ":0", "VSCODE_PID": "1234", "CHAOS_ENGINE_PLAN_PANE_MODE": "window"}, )
    assert res == "launched"
    assert popped and "--hide-scrollbar" in popped[0] and "--hide-menubar" in popped[0]

    # ce-plan shims install cleanly for POSIX and Windows.
    posix_shims = plan_pane.install_ce_plan_shim(tmp_path / "bin-posix", is_windows=False)
    assert (tmp_path / "bin-posix" / "ce-plan") in posix_shims
    win_shims = plan_pane.install_ce_plan_shim(tmp_path / "bin-win", is_windows=True)
    assert (tmp_path / "bin-win" / "ce-plan.cmd") in win_shims
    assert (tmp_path / "bin-win" / "ce-plan.ps1") in win_shims


def test_watch_scroll_and_live_pty_and_tmux_dock(tmp_path, monkeypatch, capsys):
    import fcntl, io, pty, select, shutil, struct, termios, threading, time
    from runtime import plan_pane

    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "tasks"))
    monkeypatch.delenv("LINES", raising=False)
    monkeypatch.delenv("COLUMNS", raising=False)
    monkeypatch.chdir(tmp_path)
    md = tmp_path / "s.md"
    _write(md, "\n".join(f"- [{'x' if i < 4 else ' '}] Step {i}" for i in range(1, 15)) + "\n")
    assert plan_cli.main(["new", "dj", "--from-md", str(md)]) == 0 and plan_cli.main(["approve", "dj", "--ref", "ok"]) == 0
    assert plan_cli.main(["step", "dj", "s4", "--status", "in_progress"]) == 0
    ev, buf = iter(["\x1b[<65;10;4M", "j", "g", "q"]), io.StringIO()
    monkeypatch.setattr(plan_cli.shutil, "get_terminal_size", lambda fallback=(80, 24): os.terminal_size((92, 11)))
    assert plan_cli.watch_task("dj", is_tty=True, caps=plan_render.fixed_caps(unicode=True, width=92, tty=True, color=""), out=buf, sleep=lambda _d: None, max_loops=6, project=tmp_path, input_provider=lambda: next(ev, "")) == 0
    out = buf.getvalue()
    assert out.startswith("\033[?1049h\033[?25l") and out.endswith("\033[?25h\033[?1049l") and "rows " in out and "[1]" in out
    assert plan_cli.main(["open", "--shell-init", "bash"]) == 0 and "_ce_should_wrap_plan()" in capsys.readouterr().out

    hm, hs = pty.openpty()
    fcntl.ioctl(hs, termios.TIOCSWINSZ, struct.pack("HHHH", 28, 100, 0, 0))
    cp = tmp_path / "p.py"
    _write(cp, "import shutil,sys\nfor i in range(25):print(f'L{i}',flush=True)\nc=shutil.get_terminal_size();print(f'S0={c.lines}x{c.columns}',flush=True)\ns=sys.stdin.readline().strip();c=shutil.get_terminal_size();print(f'S1={c.lines}x{c.columns}:{s}',flush=True)\n")
    cap, rcs = bytearray(), []
    th = threading.Thread(target=lambda: rcs.append(plan_pane.run_frozen_pane_dock(tmp_path, [sys.executable, str(cp)], position="bottom", size=9, tty_in_fd=hs, tty_out_fd=hs)), daemon=True)
    th.start()
    try:
        dl, acted = time.time() + 8.0, False
        while th.is_alive() and time.time() < dl:
            if select.select([hm], [], [], 0.05)[0]:
                cap.extend(os.read(hm, 16384))
            if not acted and b"ChaosEngine Plan (BOTTOM)" in cap and b"S0=18x100" in cap:
                assert plan_cli.main(["pane", "resize", "+3"]) == 0 and plan_cli.main(["pane", "move", "right", "--size", "36"]) == 0
                wait_mv = time.time() + 2.0
                while time.time() < wait_mv and not (
                    plan_pane.read_mux_ctl(tmp_path).get("main_cols") == 63 and b"ChaosEngine Plan (RIGHT)" in cap
                ):
                    if select.select([hm], [], [], 0.02)[0]:
                        cap.extend(os.read(hm, 16384))
                os.write(hm, b"\x1b[<64;5;3Mgo\n")
                acted = True
        th.join(timeout=3.0)
        while select.select([hm], [], [], 0.02)[0]:
            b = os.read(hm, 16384)
            if not b:
                break
            cap.extend(b)
    finally:
        os.close(hm)
        os.close(hs)
    dec = cap.decode("utf-8", "replace")
    assert rcs == [0] and "ChaosEngine Plan (BOTTOM)" in dec and "S0=18x100" in dec and "S1=28x63:go" in dec

    if shutil.which("tmux"):
        sn = f"ce_{os.getpid()}"
        try:
            subprocess.run(["tmux", "new-session", "-d", "-s", sn, "-x", "110", "-y", "30", "sleep 20"], check=True, timeout=5)
            p0 = subprocess.check_output(["tmux", "list-panes", "-t", sn, "-F", "#{pane_id}"], text=True).strip()
            sk = subprocess.check_output(["tmux", "display-message", "-t", sn, "-p", "#{socket_path},#{pid},0"], text=True).strip()
            te = {"TERM": "xterm-256color", "TMUX": sk, "TMUX_PANE": p0}
            for ed, fn in (("bottom", lambda a, b: int(b[0]) > int(a[0])), ("top", lambda a, b: int(a[0]) < int(b[0])), ("right", lambda a, b: int(b[1]) > int(a[1])), ("left", lambda a, b: int(a[1]) < int(b[1]))):
                assert plan_pane._spawn_native(["sh", "-c", "sleep 10"], te, position=ed, size=10 if ed in {"bottom", "top"} else 38) == "launched"
                rs = [r.split() for r in subprocess.check_output(["tmux", "list-panes", "-t", sn, "-F", "#{pane_top} #{pane_left} #{pane_id}"], text=True).strip().splitlines()]
                assert len(rs) == 2 and fn(rs[0], rs[1])
                subprocess.run(["tmux", "kill-pane", "-t", next(r[2] for r in rs if r[2] != p0)], check=True, timeout=3)
        finally:
            subprocess.run(["tmux", "kill-session", "-t", sn], check=False, timeout=3)


def test_step_plan_key_csi_size_validation_and_dead_subparsers_773(tmp_path, monkeypatch, capsys):
    from runtime import plan_pane

    # Empty rem guard and horizontal arrow / general CSI consumption without blur.
    assert plan_pane.step_plan_key("", 3, True, 10) == (0, 3, True, 0, "")
    for seq in ("\x1b[C", "\x1b[D", "\x1b[1;5C", "\x1b[200~"):
        assert plan_pane.step_plan_key(seq + "j", 3, True, 10) == (len(seq), 3, True, 0, "")
    assert plan_pane.step_plan_key("\x1b", 3, True, 10) == (1, 3, True, 0, "blur")

    # --size / --rows <= 0 exit 2; reopen_watch_pane passes int size with relative=False.
    monkeypatch.chdir(tmp_path)
    for bad_args in (["open", "--size", "0"], ["open", "--size", "-2"], ["pane", "open", "--rows", "0"]):
        assert plan_cli.main(bad_args) == 2
        capsys.readouterr()
    called: list[tuple[object, object]] = []
    monkeypatch.setattr(plan_pane, "_pid_alive", lambda _pid: True)
    monkeypatch.setattr(plan_pane, "read_mux_ctl", lambda _root: {"pid": 123, "collapsed": False})
    monkeypatch.setattr(plan_pane, "resize_watch_pane", lambda _root, spec, **_kw: called.append((spec, _kw.get("relative"))) or "resized:12")
    assert plan_pane.reopen_watch_pane(tmp_path, size=12) == "updated"
    assert called == [(12, False)] and isinstance(called[0][0], int)

    # Dead _cmd_open/_cmd_pane and duplicate subparsers removed from plan_cli.
    assert not hasattr(plan_cli, "_cmd_open")
    assert not hasattr(plan_cli, "_cmd_pane")
    sub = next(a for a in plan_cli._parser()._actions if hasattr(a, "choices") and isinstance(a.choices, dict))
    for dead in ("open", "reopen", "pane"):
        assert dead not in sub.choices


def test_watch_double_box_transition_resize_clear_and_cmd_watch_sigwinch(tmp_path, monkeypatch):
    import argparse
    import fcntl
    import io
    import pty
    import struct
    import termios
    from runtime import plan_pane

    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "tasks"))
    monkeypatch.setenv("CHAOS_ENGINE_PLAN_TERMINAL_KEY", "tty:/dev/pts/77")
    monkeypatch.delenv("CHAOS_ENGINE_PLAN_TASK", raising=False)
    md = tmp_path / "four.md"
    _write(md, "- [x] Create worktree\n- [ ] Regenerate indexes\n- [ ] Push draft PR\n- [ ] Verify CI\n")
    assert plan_cli.main(["new", "mega-780", "--from-md", str(md)]) == 0
    assert plan_cli.main(["step", "mega-780", "s2", "--status", "in_progress"]) == 0
    plan_model.bind_active_task("mega-780", session_id="sid-1", terminal_key="tty:/dev/pts/77", root=tmp_path)

    # Simulate 160-col active plan (25%) -> empty Ready state (0%) -> 92-col resize inside _VtScreen.
    cols_seq = [160, 160, 92]
    loop_idx = {"n": 0}

    class _LiveResizableBuf(io.StringIO):
        encoding = "utf-8"

        def isatty(self) -> bool:
            return True

    monkeypatch.setenv("COLORTERM", "truecolor")
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(
        plan_render.ce_ui.shutil,
        "get_terminal_size",
        lambda fallback=(80, 24): os.terminal_size((cols_seq[min(loop_idx["n"], len(cols_seq) - 1)], 20)),
    )

    chunks: list[str] = []
    buf = _LiveResizableBuf()

    def on_wait() -> None:
        chunks.append(buf.getvalue())
        buf.seek(0)
        buf.truncate(0)
        loop_idx["n"] += 1
        if loop_idx["n"] == 1:
            # Same-terminal reset transitions 25% -> 0% Ready at 160 cols.
            plan_model.begin_session("sid-2", root=tmp_path, terminal_key="tty:/dev/pts/77")

    rc = plan_cli.watch_task(
        "",
        latest=True,
        sentinel_key="tty:/dev/pts/77",
        is_tty=True,
        caps=None,
        out=buf,
        sleep=lambda _d: None,
        on_wait=on_wait,
        max_loops=2,
        project=tmp_path,
    )
    chunks.append(buf.getvalue())
    assert rc == 0

    # Frame 0 (25% at 160 cols) and Frame 1 (0% Ready at 160 cols) both pre-erase each line at col 1 (\033[2K) so exact-width 160-col VT buffers keep right borders intact.
    assert "\033[2K" in chunks[0] and "25%" in chunks[0]
    assert "\033[2K" in chunks[1] and "0%" in chunks[1] and "\033[2J" not in chunks[1]
    vt160 = plan_pane._VtScreen(20, 160)
    vt160.feed(chunks[0])
    vt160.feed(chunks[1])
    rendered_160 = "\n".join(plan_render._strip_ansi(r) for r in vt160.render_viewport())
    assert "ChaosEngine Plan · Ready" in rendered_160
    assert "25%" not in rendered_160
    for row_txt in rendered_160.splitlines()[:5]:
        stripped_r = row_txt.rstrip()
        if stripped_r:
            assert len(stripped_r) == 160
            assert stripped_r.count("│") in {0, 2}

    # Frame 2 resized 160 -> 92 cols: emits \033[2J and redraws at exact 92 cols!
    assert "\033[?2026h\033[2J\033[H" in chunks[2]
    vt160.resize(20, 92)
    vt160.feed(chunks[2])
    rendered_92 = "\n".join(plan_render._strip_ansi(r) for r in vt160.render_viewport())
    for row_txt in rendered_92.splitlines()[:5]:
        stripped_r = row_txt.rstrip()
        if stripped_r:
            assert len(stripped_r) == 92

    # Verify _cmd_watch passes caps=None (dynamic width via real PTY fd resize).
    mfd, sfd = pty.openpty()
    try:
        fcntl.ioctl(sfd, termios.TIOCSWINSZ, struct.pack("HHHH", 18, 132, 0, 0))
        captured_caps: list[object] = []
        monkeypatch.setattr(plan_cli, "watch_task", lambda *_a, **kw: captured_caps.append(kw.get("caps")) or 0)
        with os.fdopen(sfd, "w", encoding="utf-8", closefd=False) as fake_stdout:
            monkeypatch.setattr(plan_cli.sys, "stdout", fake_stdout)
            ns = argparse.Namespace(latest=True, task=None, sentinel_key="pty-k", no_alt_screen=False)
            assert plan_cli._cmd_watch(ns) == 0
        assert captured_caps == [None]
    finally:
        os.close(mfd)
        os.close(sfd)


def test_live_dual_pty_docks_and_multitab_multiserver_tmux(tmp_path, monkeypatch):
    import fcntl
    import pty
    import select
    import shutil
    import struct
    import termios
    import threading
    import time
    from runtime import plan_pane

    tasks_dir = tmp_path / ".chaos-engine-state" / "tasks"
    tasks_dir.mkdir(parents=True)
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tasks_dir))
    monkeypatch.delenv("CHAOS_ENGINE_PLAN_TERMINAL_KEY", raising=False)
    monkeypatch.delenv("CHAOS_ENGINE_PLAN_MUX", raising=False)

    child_script = tmp_path / "dock_child.py"
    _write(
        child_script,
        (
            "import os, sys\n"
            f"sys.path.insert(0, {str(runtime_root(ROOT))!r})\n"
            "import plan_model, plan_pane\n"
            "mode, sid, task_name, root = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]\n"
            "plan_model.begin_session(sid)\n"
            "steps = [plan_model.blank_step('s1', f'{task_name}-step-1', 'done'), plan_model.blank_step('s2', f'{task_name}-step-2', 'in_progress')]\n"
            "plan_model.save(plan_model.fresh_plan(task_name, steps, goal=task_name))\n"
            "plan_model.bind_active_task(task_name, session_id=sid)\n"
            "if mode == 'right':\n"
            "    plan_pane.move_watch_pane(root, 'right', size=48)\n"
            "print(f'READY:{sid}:{os.environ.get(\"CHAOS_ENGINE_PLAN_MUX\")}', flush=True)\n"
            "sys.stdin.readline()\n"
        ),
    )

    m1, s1 = pty.openpty()
    m2, s2 = pty.openpty()
    fcntl.ioctl(s1, termios.TIOCSWINSZ, struct.pack("HHHH", 26, 104, 0, 0))
    fcntl.ioctl(s2, termios.TIOCSWINSZ, struct.pack("HHHH", 26, 104, 0, 0))
    cap1, cap2, rc1, rc2 = bytearray(), bytearray(), [], []
    t1 = threading.Thread(
        target=lambda: rc1.append(
            plan_pane.run_frozen_pane_dock(
                tmp_path,
                [sys.executable, str(child_script), "right", "dock-sid-1", "dock-one-plan", str(tmp_path)],
                position="bottom",
                size=8,
                tty_in_fd=s1,
                tty_out_fd=s1,
            )
        ),
        daemon=True,
    )
    t2 = threading.Thread(
        target=lambda: rc2.append(
            plan_pane.run_frozen_pane_dock(
                tmp_path,
                [sys.executable, str(child_script), "bottom", "dock-sid-2", "dock-two-plan", str(tmp_path)],
                position="bottom",
                size=8,
                tty_in_fd=s2,
                tty_out_fd=s2,
            )
        ),
        daemon=True,
    )
    t1.start()
    t2.start()
    try:
        deadline = time.time() + 8.0
        sent_exit2 = False
        sent_exit1 = False
        while (t1.is_alive() or t2.is_alive()) and time.time() < deadline:
            rdy, _, _ = select.select([fd for fd in (m1, m2)], [], [], 0.05)
            if m1 in rdy:
                cap1.extend(os.read(m1, 16384))
            if m2 in rdy:
                cap2.extend(os.read(m2, 16384))
            d1 = cap1.decode("utf-8", "replace")
            d2 = cap2.decode("utf-8", "replace")
            if not sent_exit2 and "dock-one-plan" in d1 and "dock-two-plan" in d2:
                assert len(plan_pane.live_watchers(tmp_path)) >= 2
                os.write(m2, b"done2\n")
                sent_exit2 = True
            if sent_exit2 and not t2.is_alive() and not sent_exit1:
                # After Dock 2 closes, Dock 1 is STILL registered as live watcher!
                assert len(plan_pane.live_watchers(tmp_path)) >= 1
                os.write(m1, b"done1\n")
                sent_exit1 = True
        if not sent_exit2:
            os.write(m2, b"done2\n")
        if not sent_exit1:
            os.write(m1, b"done1\n")
        t2.join(timeout=3.0)
        t1.join(timeout=3.0)
    finally:
        for fd in (m1, s1, m2, s2):
            try:
                os.close(fd)
            except OSError:
                pass

    dec1 = cap1.decode("utf-8", "replace")
    dec2 = cap2.decode("utf-8", "replace")
    assert rc1 == [0] and rc2 == [0]
    assert "dock-one-plan" in dec1 and "dock-two-plan" not in dec1
    assert "dock-two-plan" in dec2 and "dock-one-plan" not in dec2
    assert "ChaosEngine Plan (BOTTOM)" in dec2

    # Live real tmux multi-tab (2 windows @0 and @1) + 2 separate tmux server sockets!
    if shutil.which("tmux"):
        srv_a = f"ce_srva_{os.getpid()}"
        srv_b = f"ce_srvb_{os.getpid()}"
        ws_tmux = tmp_path / "tmux-multi"
        ws_tmux.mkdir()
        (ws_tmux / ".chaos-engine").symlink_to(ROOT / "harness", target_is_directory=True)
        try:
            subprocess.run(["tmux", "-L", srv_a, "new-session", "-d", "-s", "main", "-x", "120", "-y", "30", "sleep 25"], check=True, timeout=5)
            p_tab0 = subprocess.check_output(["tmux", "-L", srv_a, "list-panes", "-t", "main:0", "-F", "#{pane_id}"], text=True).strip()
            # Open second tab (window 1) and keep focus on window 1 while launching pane for window 0!
            subprocess.run(["tmux", "-L", srv_a, "new-window", "-t", "main", "sleep 25"], check=True, timeout=5)
            p_tab1 = subprocess.check_output(["tmux", "-L", srv_a, "list-panes", "-t", "main:1", "-F", "#{pane_id}"], text=True).strip()
            sk_a = subprocess.check_output(["tmux", "-L", srv_a, "display-message", "-t", "main:0", "-p", "#{socket_path},#{pid},0"], text=True).strip()

            env_tab0 = {"TERM": "xterm-256color", "TMUX": sk_a, "TMUX_PANE": p_tab0, "CHAOS_ENGINE_STICKY_CHECKLIST": "1", "CHAOS_ENGINE_PLAN_AUTO_PANE": "1"}
            env_tab1 = {"TERM": "xterm-256color", "TMUX": sk_a, "TMUX_PANE": p_tab1, "CHAOS_ENGINE_STICKY_CHECKLIST": "1", "CHAOS_ENGINE_PLAN_AUTO_PANE": "1"}

            assert plan_pane.maybe_launch_watch_pane(ws_tmux, env=env_tab0) == "launched"
            panes_w0 = subprocess.check_output(["tmux", "-L", srv_a, "list-panes", "-t", "main:0", "-F", "#{pane_id}"], text=True).strip().splitlines()
            panes_w1 = subprocess.check_output(["tmux", "-L", srv_a, "list-panes", "-t", "main:1", "-F", "#{pane_id}"], text=True).strip().splitlines()
            assert len(panes_w0) == 2 and len(panes_w1) == 1

            # Window 1 launches its OWN watch pane without being blocked by Window 0's sentinel!
            assert plan_pane.maybe_launch_watch_pane(ws_tmux, env=env_tab1) == "launched"
            panes_w1_after = subprocess.check_output(["tmux", "-L", srv_a, "list-panes", "-t", "main:1", "-F", "#{pane_id}"], text=True).strip().splitlines()
            assert len(panes_w1_after) == 2

            # Separate tmux server B ALSO has %0; socket-qualified terminal key prevents collision!
            subprocess.run(["tmux", "-L", srv_b, "new-session", "-d", "-s", "main", "-x", "120", "-y", "30", "sleep 25"], check=True, timeout=5)
            p_srvb = subprocess.check_output(["tmux", "-L", srv_b, "list-panes", "-t", "main:0", "-F", "#{pane_id}"], text=True).strip()
            sk_b = subprocess.check_output(["tmux", "-L", srv_b, "display-message", "-t", "main:0", "-p", "#{socket_path},#{pid},0"], text=True).strip()
            env_srvb = {"TERM": "xterm-256color", "TMUX": sk_b, "TMUX_PANE": p_srvb, "CHAOS_ENGINE_STICKY_CHECKLIST": "1", "CHAOS_ENGINE_PLAN_AUTO_PANE": "1"}
            assert plan_pane._window_key(env_tab0, ws_tmux) != plan_pane._window_key(env_srvb, ws_tmux)
            assert plan_pane.maybe_launch_watch_pane(ws_tmux, env=env_srvb) == "launched"
            panes_srvb = subprocess.check_output(["tmux", "-L", srv_b, "list-panes", "-t", "main:0", "-F", "#{pane_id}"], text=True).strip().splitlines()
            assert len(panes_srvb) == 2
        finally:
            subprocess.run(["tmux", "-L", srv_a, "kill-server"], check=False, timeout=3)
            subprocess.run(["tmux", "-L", srv_b, "kill-server"], check=False, timeout=3)


def test_adversarial_2d_vt_physics_transitions_conpty_autowrap_cp1252_and_tmux_project_anchor(tmp_path, monkeypatch):
    import io
    import shutil
    import time
    from runtime import plan_pane

    # 1. Independent strict 2D VT simulator checking BOTH xterm-strict EL0 (erases col==cols-1) AND non-xenl immediate wrap (ConPTY).
    class _StrictVtSim:
        def __init__(self, rows: int, cols: int, *, xenl: bool) -> None:
            self.rows, self.cols, self.xenl = rows, cols, xenl
            self.grid = [[" "] * cols for _ in range(rows)]
            self.cx, self.cy, self.lcf, self.scrolls = 0, 0, False, 0

        def resize(self, rows: int, cols: int) -> None:
            self.grid = [(r + [" "] * cols)[:cols] for r in self.grid[:rows]] + [[" "] * cols for _ in range(max(0, rows - len(self.grid)))]
            self.rows, self.cols = rows, cols
            self.cx, self.cy, self.lcf = min(self.cx, cols - 1), min(self.cy, rows - 1), False

        def _lf(self) -> None:
            self.lcf = False
            if self.cy + 1 >= self.rows:
                self.grid.pop(0)
                self.grid.append([" "] * self.cols)
                self.scrolls += 1
            else:
                self.cy += 1

        def feed(self, data: str) -> None:
            i = 0
            while i < len(data):
                ch = data[i]
                if ch == "\x1b" and i + 1 < len(data) and data[i + 1] == "[":
                    j = i + 2
                    while j < len(data) and not ("@" <= data[j] <= "~"):
                        j += 1
                    params, cmd = data[i + 2 : j], (data[j] if j < len(data) else "")
                    i = j + 1
                    if params.startswith("?") or cmd == "m":
                        continue
                    nums = [int(p) if p.isdigit() else 0 for p in (params.split(";") if params else [])]
                    p1 = nums[0] if nums else 0
                    p2 = nums[1] if len(nums) > 1 else 0
                    self.lcf = False
                    if cmd in {"H", "f"}:
                        self.cy = max(0, min(self.rows - 1, (p1 or 1) - 1))
                        self.cx = max(0, min(self.cols - 1, (p2 or 1) - 1))
                    elif cmd == "K":
                        rng = range(self.cx, self.cols) if p1 == 0 else (range(0, self.cx + 1) if p1 == 1 else range(0, self.cols))
                        for x in rng:
                            self.grid[self.cy][x] = " "
                    elif cmd == "J":
                        if p1 in {2, 3}:
                            self.grid = [[" "] * self.cols for _ in range(self.rows)]
                        elif p1 == 0:
                            for x in range(self.cx, self.cols):
                                self.grid[self.cy][x] = " "
                            for y in range(self.cy + 1, self.rows):
                                self.grid[y] = [" "] * self.cols
                    continue
                i += 1
                if ch == "\r":
                    self.cx, self.lcf = 0, False
                elif ch == "\n":
                    self._lf()
                elif ord(ch) >= 32:
                    w = plan_pane._cw(ch)
                    if w == 0:
                        continue
                    if self.lcf:
                        self.cx = 0
                        self._lf()
                    if self.cx + w > self.cols:
                        self.cx = 0
                        self._lf()
                    self.grid[self.cy][self.cx] = ch
                    if w == 2 and self.cx + 1 < self.cols:
                        self.grid[self.cy][self.cx + 1] = ""
                    if self.cx + w >= self.cols:
                        if self.xenl:
                            self.cx = self.cols - 1
                            self.lcf = True
                        else:
                            self.cx = 0
                            self._lf()
                    else:
                        self.cx += w

        def lines(self) -> list[str]:
            return ["".join(c for c in r if c != "").rstrip() for r in self.grid]

    steps6 = [
        plan_model.blank_step("s1", "Create isolated worktree", "done"),
        plan_model.blank_step("s2", "Run 5 deterministic generators", "in_progress"),
        plan_model.blank_step("s3", "Audit concurrency & atomic I/O", "pending"),
        plan_model.blank_step("s4", "Verify 2D VT screen-buffer physics", "pending"),
        plan_model.blank_step("s5", "Audit cross-OS terminal spawning", "pending"),
        plan_model.blank_step("s6", "Run all 6 CI test shards", "pending"),
    ]
    steps6[1]["activeText"] = "Validating bootstrap and reference sync"
    active_plan = {"task": "adv-6", "explanation": "Adversarial 6-step matrix", "steps": steps6}

    for xenl in (True, False):
        sim = _StrictVtSim(14, 160, xenl=xenl)
        vt = plan_pane._VtScreen(14, 160)
        transitions = [
            (160, 14, False, active_plan),
            (160, 14, False, None),
            (120, 14, True, None),
            (80, 14, True, active_plan),
            (45, 14, True, active_plan),
            (160, 14, True, active_plan),
        ]
        for cols, rows, resized, pl in transitions:
            if resized:
                sim.resize(rows, cols)
                vt.resize(rows, cols)
            caps = plan_render.fixed_caps(unicode=True, width=cols, tty=True, color="truecolor")
            max_r = rows - 1
            raw_f = (
                plan_render.render_empty_tui(caps, session_id="ccade3f3-ac1", elapsed_seconds=12)
                if pl is None
                else plan_render.render_tui(pl, caps, elapsed_seconds=12, max_rows=max_r)
            )
            expected_rows = len(raw_f.rstrip("\n").splitlines()[:max_r])
            tty_f = plan_cli._format_tty_frame(raw_f, full_clear=resized, max_lines=max_r, term_rows=rows)
            sim.feed(tty_f)
            vt.feed(tty_f)
            assert sim.scrolls == 0
            sim_lines = sim.lines()
            assert sim_lines[0].startswith("╭") and sim_lines[0].endswith("╮")
            assert sim_lines[expected_rows - 1].startswith("╰") and sim_lines[expected_rows - 1].endswith("╯")
            for r_idx in range(1, expected_rows - 1):
                assert sim_lines[r_idx].startswith("│") and sim_lines[r_idx].endswith("│")
            for r_idx in range(expected_rows, rows):
                assert sim_lines[r_idx] == ""
            if pl is None:
                assert all("17%" not in ln and "25%" not in ln for ln in sim_lines)

    # 2. _VtScreen preserves pending-wrap (LCF) across SGR \x1b[0m and joins ZWJ emoji clusters.
    vt_sgr = plan_pane._VtScreen(4, 10)
    vt_sgr.feed("\x1b[32m" + ("A" * 10) + "\x1b[0mB")
    vp = [plan_render._strip_ansi(r).rstrip() for r in vt_sgr.render_viewport()]
    assert vp[0] == "A" * 10 and vp[1] == "B"

    # 3. Non-UTF-8 cp1252 / ascii stream never raises UnicodeEncodeError even when titles have Emoji & CJK.
    class _StrictCp1252Tty:
        encoding = "cp1252"

        def __init__(self) -> None:
            self.raw = io.BytesIO()

        def isatty(self) -> bool:
            return True

        def write(self, s: str) -> int:
            self.raw.write(s.encode("cp1252"))
            return len(s)

        def flush(self) -> None:
            pass

    tdir = tmp_path / ".chaos-engine-state" / "tasks"
    tdir.mkdir(parents=True)
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tdir))
    uni_plan = plan_model.fresh_plan(
        "cp1252-job",
        [plan_model.blank_step("s1", "Deploy 🚀 日本語 👨‍💻 box ✓", "in_progress")],
        goal="Unicode 🚀 goal",
    )
    plan_model.save(uni_plan)
    cp_sink = _StrictCp1252Tty()
    assert plan_cli.watch_task("cp1252-job", is_tty=True, out=cp_sink, sleep=lambda _d: None, max_loops=0, project=tmp_path) == 0
    assert b"ChaosEngine Plan" in cp_sink.raw.getvalue() or b"[>]" in cp_sink.raw.getvalue()

    # 4. Stale inherited CODEX_THREAD_ID in watch pane env does NOT freeze watcher when tab starts a new session.
    monkeypatch.setenv("CODEX_THREAD_ID", "stale-inherited-sid")
    plan_model.begin_session("stale-inherited-sid", root=tmp_path, terminal_key="tmux:%42", now=100.0)
    plan_model.bind_active_task("cp1252-job", session_id="stale-inherited-sid", terminal_key="tmux:%42", root=tmp_path, now=101.0)
    assert plan_cli.latest_active_task(root=tmp_path, terminal_key="tmux:%42") == "cp1252-job"
    plan_model.begin_session("fresh-tab-sid", root=tmp_path, terminal_key="tmux:%42", now=200.0)
    assert plan_cli.latest_active_task(root=tmp_path, terminal_key="tmux:%42") is None

    # 5. Live tmux server started in fake_home anchors spawned watcher to sub/repo via --project & -c.
    if shutil.which("tmux"):
        srv = f"ce_proj_anc_{os.getpid()}"
        fake_home = tmp_path / "fake_home"
        sub_repo = tmp_path / "nested" / "repo"
        fake_home.mkdir()
        sub_repo.mkdir(parents=True)
        (sub_repo / ".chaos-engine").symlink_to(ROOT / "harness", target_is_directory=True)
        try:
            subprocess.run(["tmux", "-L", srv, "new-session", "-d", "-s", "m", "-c", str(fake_home), "sleep 20"], check=True, timeout=5)
            p0 = subprocess.check_output(["tmux", "-L", srv, "list-panes", "-t", "m:0", "-F", "#{pane_id}"], text=True).strip()
            sk = subprocess.check_output(["tmux", "-L", srv, "display-message", "-t", "m:0", "-p", "#{socket_path},#{pid},0"], text=True).strip()
            tenv = {"TERM": "xterm-256color", "TMUX": sk, "TMUX_PANE": p0, "CHAOS_ENGINE_STICKY_CHECKLIST": "1", "CHAOS_ENGINE_PLAN_AUTO_PANE": "1"}
            assert plan_pane.maybe_launch_watch_pane(sub_repo, env=tenv) == "launched"
            deadline = time.time() + 4.0
            while time.time() < deadline and not plan_pane.live_watchers(sub_repo):
                time.sleep(0.1)
            assert len(plan_pane.live_watchers(sub_repo)) == 1
            assert not (fake_home / ".chaos-engine-state").exists()
        finally:
            subprocess.run(["tmux", "-L", srv, "kill-server"], check=False, timeout=3)


def test_rc05_no_global_window_size_home_cursor_parking_and_multiclient_tmux_clamp(tmp_path, monkeypatch):
    from runtime import plan_pane

    # 1) _format_tty_frame parks hidden cursor at (1, 1) even when len(lines) >= term_rows so tmux never pans right.
    box = plan_render.render_empty_tui(plan_render.fixed_caps(unicode=True, width=84, tty=True, color="truecolor"), session_id="b361f645-286")
    raw_lines = box.rstrip("\n").splitlines()
    framed = plan_cli._format_tty_frame(box, full_clear=False, max_lines=len(raw_lines), term_rows=len(raw_lines))
    assert framed.endswith("\033[1;1H\033[?7h\033[?2026l")
    vt = plan_pane._VtScreen(len(raw_lines), 84)
    vt.feed(framed)
    assert (vt.cy, vt.cx) == (0, 0)
    for r in vt.render_viewport():
        plain_r = plan_render._strip_ansi(r).rstrip()
        if plain_r:
            assert len(plain_r) == 84

    # 2) _spawn_native with real socket file sets mouse on WITHOUT mutating global window-size latest.
    fake_sock = tmp_path / "tmux.sock"
    fake_sock.write_text("", encoding="utf-8")
    ran_cmds: list[list[str]] = []
    monkeypatch.setattr(plan_pane.shutil, "which", lambda name: "/usr/bin/tmux" if name == "tmux" else None)
    monkeypatch.setattr(plan_pane.subprocess, "run", lambda argv, **_kw: ran_cmds.append(list(argv)) or type("R", (), {"returncode": 0, "stdout": ""})())
    assert plan_pane._spawn_native(["ce-plan"], {"TMUX": f"{fake_sock},123,0", "TMUX_PANE": "%3"}, position="bottom", size=10) == "launched"
    assert not any("window-size" in cmd for cmd in ran_cmds)
    assert any("mouse" in cmd for cmd in ran_cmds)

    # 3) Multi-client tmux width clamp picks narrowest non-ignore-size client (e.g. 76-col ROG Pocket Term vs 160-col desktop),
    #    ignores passive ignore-size viewers, and never clamps unrelated pty fds whose ttyname != pane_tty.
    plan_pane.invalidate_tmux_width_cache()

    def fake_tmux_run(argv, **_kw):
        if "display-message" in argv:
            return type("R", (), {"returncode": 0, "stdout": "headed-ro0\t/dev/pts/fake99\t160\t160\n"})()
        if "list-clients" in argv:
            return type("R", (), {"returncode": 0, "stdout": "160\tfocused\n76\tattached\n52\tignore-size,ro\n"})()
        return type("R", (), {"returncode": 0, "stdout": ""})()

    monkeypatch.setattr(plan_pane.subprocess, "run", fake_tmux_run)
    env_tmux = {"TMUX": f"{fake_sock},123,0", "TMUX_PANE": "%3"}
    assert plan_pane.tmux_client_min_width(env_tmux) == 76
    monkeypatch.setattr(plan_pane.os, "ttyname", lambda _fd: "/dev/pts/other")
    assert plan_pane.clamp_tmux_tty_width(1, 160, env_tmux) == 160
    monkeypatch.setattr(plan_pane.os, "ttyname", lambda _fd: "/dev/pts/fake99")
    assert plan_pane.clamp_tmux_tty_width(1, 160, env_tmux) == 76


def test_838_sleep_watch_fd_none_sleeps_without_spin(monkeypatch) -> None:
    slept: list[float] = []
    monkeypatch.setattr(plan_cli.time, "sleep", slept.append)

    class _HeadlessWt:
        fd = None

        def wake(self, _timeout: float) -> bool:
            return False

    plan_cli._sleep_watch(0.25, current="x", latest=False, is_tty=True, sleep=plan_cli.time.sleep, wake=_HeadlessWt().wake)
    assert slept and abs(sum(slept) - 0.25) < 1e-6


def test_838_watch_signature_tracks_goal_revision_and_step_title(tmp_path: Path, monkeypatch) -> None:
    import io

    tasks = tmp_path / "tasks"
    ws = tmp_path / "repo"
    ws.mkdir()
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tasks))
    monkeypatch.setenv("CHAOS_ENGINE_SESSION_ID", "sig-watch-1")
    monkeypatch.setattr(plan_cli.time, "sleep", lambda _s: None)

    plan = plan_model.fresh_plan("sig-task", [plan_model.blank_step("s1", "Original step", "in_progress")], goal="Goal A", now=1.0)
    plan_model.save(plan)
    plan_model.bind_active_task("sig-task", session_id="sig-watch-1", terminal_key="tmux:%31", root=ws)

    # First draw records initial signature; after loop 1, mutate goal + title + revision while keeping status same.
    loop_count = 0

    def mutate_on_wait() -> None:
        nonlocal loop_count
        loop_count += 1
        if loop_count == 1:
            cur = plan_model.load("sig-task")
            cur["goal"] = "Goal B"
            cur["revision"] = int(cur["revision"]) + 1
            cur["steps"][0]["title"] = "Updated title"
            plan_model.save(cur)

    sink = io.StringIO()
    caps = plan_render.fixed_caps(unicode=False, width=80, tty=False)
    rc = plan_cli.watch_task(
        "sig-task",
        poll_s=0.01,
        max_loops=2,
        caps=caps,
        out=sink,
        project=ws,
        on_wait=mutate_on_wait,
        sentinel_key="tmux:%31",
        session_id="sig-watch-1",
    )
    assert rc == 0
    lines = [ln for ln in sink.getvalue().splitlines() if ln.strip()]
    assert len(lines) == 2
    assert lines[0] == "0/1 done"
    assert lines[1] == "s1 in_progress 0/1 done"
