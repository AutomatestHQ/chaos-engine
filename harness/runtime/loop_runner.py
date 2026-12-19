#!/usr/bin/env python3
"""Hookless outer continuation runner (#495 REQ-5 Adapter 3).

Drives any headless CLI worker in a bounded loop governed by
``hooks/continuation_gate.py:evaluate_continuation`` and enforces
``rules/operation_boundary.py`` on every iteration and child git call (#493).
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import signal
import stat
import subprocess  # nosec B404 - executes explicit owner-configured worker command
import sys
import tempfile
import threading
import time
from pathlib import Path, PureWindowsPath
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]


def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)


def _load_module(name: str, path: Path) -> Any:
    mod = _ce_load_module(name, path)
    return mod


def _check_command_boundary(command_text: str, workdir: Path, boundary_mod: Any) -> str:
    blocks = boundary_mod.command_blocks(workdir, command_text)
    if blocks:
        return "\n".join(str(b) for b in blocks)
    return ""


def _install_git_boundary_shim(bin_dir: Path, real_git: str) -> None:
    shim = bin_dir / "git"
    boundary_path = _ROOT / "rules" / "operation_boundary.py"
    code = f"""#!{sys.executable}
import importlib.util
import os
import shlex
import sys
from pathlib import Path

def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = {str(_ROOT)!r}
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)


_REAL_GIT = {real_git!r}
_BOUNDARY = Path({str(boundary_path)!r})

def _blocked(args: list[str]) -> str:
    if not _BOUNDARY.is_file():
        return ""
    mod = _ce_load_module("_ce_git_shim_ob", _BOUNDARY)
    cmd_str = "git " + shlex.join(args)
    blocks = mod.command_blocks(Path.cwd(), cmd_str)
    if blocks:
        return "\\n".join(str(b) for b in blocks)
    return ""

def main() -> int:
    msg = _blocked(sys.argv[1:])
    if msg:
        sys.stderr.write("blocked: operation_boundary\\n" + msg + "\\n")
        return 126
    os.execv(_REAL_GIT, [_REAL_GIT, *sys.argv[1:]])
    return 126

if __name__ == "__main__":
    raise SystemExit(main())
"""
    shim.write_text(code, encoding="utf-8")
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _substitute_prompt(cmd: list[str], prompt: str) -> list[str]:
    return [prompt if tok == "{prompt}" else tok.replace("{prompt}", prompt) for tok in cmd]


def build_claude_echo_args(argv: list[str]) -> list[str]:
    """Add `--replay-user-messages` for headless Claude CLI before prompt substitution."""
    if not argv:
        return []
    head = (PureWindowsPath(argv[0]) if ("\\" in argv[0] or ":" in argv[0]) else Path(argv[0])).name.casefold()
    if head in {"claude", "claude.exe", "claude-code", "claude.cmd", "claude.bat"}:
        flags: list[str] = []
        for tok in argv[1:]:
            if tok == "--":
                break
            flags.append(tok)
        if "--replay-user-messages" not in flags and any(
            t in {"-p", "--print"} or t.startswith("--print=") for t in flags
        ):
            return [argv[0], "--replay-user-messages", *argv[1:]]
    return list(argv)


def is_echoed_user_prompt(line: str, expected_prompt: str) -> bool:
    """True when a streamed JSON line echoes the non-empty queued user prompt."""
    if not expected_prompt:
        return False
    text = line.strip()
    if not text.startswith("{"):
        return False
    try:
        msg = json.loads(text)
    except ValueError:
        return False
    if not isinstance(msg, dict) or msg.get("type") not in {"user", "user_message"}:
        return False
    inner = msg.get("message", msg)
    content = inner.get("content") if isinstance(inner, dict) else None
    if isinstance(content, str):
        return content == expected_prompt
    if isinstance(content, list):
        texts = [str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        return bool(texts) and "".join(texts) == expected_prompt
    return False


class ActivityHeartbeat:
    """Throttled regular-file heartbeat (`O_NOFOLLOW | O_NONBLOCK`, FD-utime safe, <= 1 touch/interval)."""

    def __init__(self, path: Path, *, min_interval_sec: float = 5.0) -> None:
        self.path = Path(path)
        self.min_interval_sec = max(0.0, float(min_interval_sec))
        self._last_touch: float | None = None
        self._lock = threading.Lock()

    def touch(self, *, force: bool = False) -> bool:
        with self._lock:
            now = time.monotonic()
            if not force and self._last_touch is not None and (now - self._last_touch) < self.min_interval_sec:
                return False
            self.path.parent.mkdir(parents=True, exist_ok=True)
            flags = os.O_CREAT | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            fd = os.open(str(self.path), flags, 0o600)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise ValueError(f"activity heartbeat is not a regular file: {self.path}")
                os.write(fd, b"")
                if os.utime in getattr(os, "supports_fd", ()):
                    os.utime(fd, None)
            finally:
                os.close(fd)
            if os.utime not in getattr(os, "supports_fd", ()) and os.utime in getattr(os, "supports_follow_symlinks", ()):
                os.utime(self.path, None, follow_symlinks=False)
            self._last_touch = now
            return True


def _run_with_heartbeat(
    argv: list[str],
    *,
    cwd: str,
    env: dict[str, str],
    prompt: str,
    timeout: float | None,
    heartbeat: ActivityHeartbeat | None,
    echoed_out: list[str] | None = None,
) -> tuple[int, str, str]:
    kwargs: dict[str, Any] = {}
    if os.name == "posix":
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(  # nosec B603 - explicit owner-configured worker command
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        **kwargs,
    )
    out_chunks: list[str] = []
    err_chunks: list[str] = []

    def _drain(stream: Any, buf: list[str], *, check_echo: bool = False) -> None:
        if stream is None:
            return
        try:
            for chunk in iter(stream.readline, ""):
                if check_echo and echoed_out is not None and is_echoed_user_prompt(chunk, prompt):
                    echoed_out.append(chunk)
                    continue
                buf.append(chunk)
                if heartbeat is not None and proc.poll() is None:
                    try:
                        heartbeat.touch()
                    except (OSError, ValueError):
                        pass
        except (OSError, ValueError):
            pass

    def _feed_stdin() -> None:
        if proc.stdin is None:
            return
        try:
            proc.stdin.write(prompt)
            proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass

    t_in = threading.Thread(target=_feed_stdin, daemon=True)
    t_out = threading.Thread(target=_drain, args=(proc.stdout, out_chunks), kwargs={"check_echo": True}, daemon=True)
    t_err = threading.Thread(target=_drain, args=(proc.stderr, err_chunks), daemon=True)
    t_in.start()
    t_out.start()
    t_err.start()
    try:
        rc = proc.wait(timeout=timeout)
    except BaseException:
        try:
            if proc.returncode is None:
                if os.name == "posix" and hasattr(os, "killpg"):
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError, OSError):
                        proc.kill()
                else:
                    proc.kill()
        except (ProcessLookupError, PermissionError, OSError):
            pass
        try:
            proc.wait(timeout=5)
        except (subprocess.TimeoutExpired, OSError):
            pass
        raise
    finally:
        t_in.join(timeout=1)
        t_out.join(timeout=2)
        t_err.join(timeout=2)
        for s in (proc.stdin, proc.stdout, proc.stderr):
            if s is not None:
                try:
                    s.close()
                except (OSError, ValueError):
                    pass
    return rc, "".join(out_chunks), "".join(err_chunks)


def run_loop(
    task_name: str,
    cmd: list[str],
    *,
    max_iterations: int = 25,
    idle_timeout: float = 300.0,
    session_id: str = "",
    workdir: str = "",
    check_cmd: str = "",
    activity_path: str = "",
) -> int:
    """Execute *cmd* repeatedly until *task_name* closes or continuation halts."""
    if not cmd:
        print("tool.py loop: headless command after `--` is required", file=sys.stderr)
        return 2

    cg = _load_module("_ce_loop_cg", _ROOT / "hooks" / "continuation_gate.py")
    ledger_mod = _load_module("_ce_loop_ledger", _ROOT / "runtime" / "task_ledger.py")
    boundary_mod = _load_module("_ce_loop_ob", _ROOT / "rules" / "operation_boundary.py")

    if workdir:
        wd = Path(workdir).resolve()
    else:
        rows = ledger_mod.entries(task_name) if ledger_mod.ledger(task_name).is_file() else []
        recorded_wd = ledger_mod.last_field(rows, "workdir") if rows else ""
        wd = Path(str(recorded_wd)).resolve() if recorded_wd else Path.cwd()

    real_git = shutil.which("git") or "git"
    hb = ActivityHeartbeat(Path(activity_path)) if activity_path else None

    with tempfile.TemporaryDirectory(prefix="ce-loop-bin-") as tmp_bin:
        bin_dir = Path(tmp_bin)
        if os.path.isabs(real_git) and os.path.exists(real_git):
            _install_git_boundary_shim(bin_dir, real_git)

        while True:
            decision = cg.evaluate_task_stop(
                ledger_mod,
                wd,
                session_id=session_id,
                task_name=task_name,
                max_iterations=max_iterations,
                record_progress=True,
            )
            reason = str(decision.get("reason") or "")
            if not decision.get("continue_loop"):
                if reason == "all_items_closed":
                    if check_cmd:
                        all_files = ledger_mod._all_item_files(task_name)
                        chk = cg.run_check_command(wd, check_cmd, all_files)
                        if int(chk.get("returncode", 1)) != 0:
                            print("blocked: harness check failed", file=sys.stderr)
                            return 2
                    print(f"{task_name}: all_items_closed")
                    return 0
                print(reason, file=sys.stderr)
                return 2

            cmd_text = shlex.join(cmd)
            blocked = _check_command_boundary(cmd_text, wd, boundary_mod)
            if blocked:
                print(f"blocked: operation_boundary\n{blocked}", file=sys.stderr)
                return 2

            prompt = str(decision.get("prompt") or "")
            argv = _substitute_prompt(build_claude_echo_args(cmd), prompt)
            child_env = os.environ.copy()
            child_env["CHAOS_ENGINE_LOOP_PROMPT"] = prompt
            child_env["CHAOS_ENGINE_LOOP_TASK"] = task_name
            child_env["CHAOS_ENGINE_LOOP_ITERATION"] = str(decision.get("iterations_used", 0))
            if session_id:
                child_env["CHAOS_ENGINE_SESSION_ID"] = session_id
            child_env["PATH"] = f"{bin_dir}{os.pathsep}{child_env.get('PATH', '')}"

            # Drain echoed queued-prompt lines out of stdout so they cannot trip heartbeat or sentinel checks.
            echoed_lines: list[str] = []
            try:
                rc, stdout_txt, stderr_txt = _run_with_heartbeat(
                    argv,
                    cwd=str(wd),
                    env=child_env,
                    prompt=prompt,
                    timeout=idle_timeout if idle_timeout > 0 else None,
                    heartbeat=hb,
                    echoed_out=echoed_lines,
                )
            except subprocess.TimeoutExpired:
                print("blocked: idle_timeout", file=sys.stderr)
                return 124
            except KeyboardInterrupt:
                cg.set_cont_flags(ledger_mod.tasks_root(), task_name, user_aborted=True)
                print("user_aborted", file=sys.stderr)
                return 130

            completed = subprocess.CompletedProcess(argv, rc, stdout_txt, stderr_txt)

            if completed.stdout:
                print(completed.stdout, end="")
            if completed.stderr:
                print(completed.stderr, end="", file=sys.stderr)

            if completed.returncode == 130:
                cg.set_cont_flags(ledger_mod.tasks_root(), task_name, user_aborted=True)
                print("user_aborted", file=sys.stderr)
                return 130

            combined_err = (completed.stderr or "") + "\n" + (completed.stdout or "")
            if (
                completed.returncode == 126
                or "blocked: operation_boundary" in combined_err
                or "ChaosEngine rejected" in combined_err
            ):
                return 2

            if check_cmd:
                all_files = ledger_mod._all_item_files(task_name)
                chk = cg.run_check_command(wd, check_cmd, all_files)
                tasks_dir = ledger_mod.tasks_root()
                state = cg.load_cont_state(tasks_dir, task_name)
                if int(chk.get("returncode", 1)) == 0:
                    state["same_fail_hash_count"] = 0
                    state["last_fail_hash"] = ""
                else:
                    fhash = str(chk.get("fail_hash") or "check-fail")
                    if fhash == state.get("last_fail_hash"):
                        state["same_fail_hash_count"] = int(state.get("same_fail_hash_count", 0)) + 1
                    else:
                        state["same_fail_hash_count"] = 1
                        state["last_fail_hash"] = fhash
                cg.save_cont_state(tasks_dir, task_name, state)


def parse_args(argv: list[str] | None = None) -> tuple[argparse.Namespace, list[str]]:
    raw = list(sys.argv[1:] if argv is None else argv)
    if "--" in raw:
        sep = raw.index("--")
        head, tail = raw[:sep], raw[sep + 1 :]
    else:
        head, tail = raw, []

    parser = argparse.ArgumentParser(
        prog="tool.py loop",
        description=__doc__,
        allow_abbrev=False,
    )
    parser.add_argument("task", help="Task ledger name")
    parser.add_argument(
        "--max-iterations",
        type=int,
        default=25,
        help="Maximum continuation iterations (default: 25)",
    )
    parser.add_argument(
        "--idle-timeout",
        type=float,
        default=300.0,
        help="Per-iteration idle/subprocess timeout in seconds (default: 300)",
    )
    parser.add_argument("--session-id", default="", help="Session ID scope for ledger matching")
    parser.add_argument("--workdir", default="", help="Work root override")
    parser.add_argument("--check", dest="check_cmd", default="", help="Harness-run Check command")
    parser.add_argument("--activity-path", dest="activity_path", default="", help="Throttled activity heartbeat file")
    parser.add_argument("extra", nargs=argparse.REMAINDER, help=argparse.SUPPRESS)
    ns = parser.parse_args(head)
    cmd = tail if tail else list(ns.extra)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    return ns, cmd


def main(argv: list[str] | None = None) -> int:
    ns, cmd = parse_args(argv)
    return run_loop(
        ns.task,
        cmd,
        max_iterations=ns.max_iterations,
        idle_timeout=ns.idle_timeout,
        session_id=ns.session_id,
        workdir=ns.workdir,
        check_cmd=ns.check_cmd,
        activity_path=ns.activity_path,
    )


if __name__ == "__main__":
    raise SystemExit(main())
