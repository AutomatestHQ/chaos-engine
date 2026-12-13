#!/usr/bin/env python3
"""tool.py plan: local plan commands. No model calls.

The sticky GitHub mirror is the only network path. It stays off unless
``plan.sticky_comment`` is true in the project install config.
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
import re
import shutil
import signal
import sys
import time
from pathlib import Path

_DIR = str(Path(__file__).resolve().parent)
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)

import plan_gate  # noqa: E402
import plan_model  # noqa: E402
import plan_pane  # noqa: E402
import plan_render  # noqa: E402
import plan_sticky  # noqa: E402

USAGE = """\
usage: tool.py plan new TASK (--from plan.json | --from-md checklist.md) [--goal TEXT] [--triage TEXT] [--replace]
       tool.py plan show TASK [--format term|md|mermaid|html|json|compact] [--out PATH] [--pr-section]
       tool.py plan step TASK STEP --status STATUS [--evidence KIND:REF]... [--note TEXT]
       tool.py plan edit TASK (--add TITLE [--after ID] | --remove ID | --move ID --after ID | --retitle ID TEXT)
       tool.py plan approve TASK [--comment STEP:TEXT]... [--code CODE] [--ref TEXT]
       tool.py plan approve TASK --request-code
       tool.py plan stop TASK
       tool.py plan clear [TASK]
       tool.py plan gate TASK
       tool.py plan watch TASK [--no-alt-screen]
       tool.py plan watch --latest [--sentinel-key KEY] [--project PATH] [--no-alt-screen]
       tool.py plan open [--restart] [--no-alt-screen] [--window] [--position EDGE] [--size N] [--shell-init [SH]] [wrap -- CMD...]
       tool.py plan pane [open|status|close|resize|move|toggle] [VALUE] [--position EDGE] [--size N]
       tool.py plan walkthrough TASK [--format md|html] [--out PATH]

exit 0 ok, 1 validation, 2 usage, 4 awaiting, 5 stopped, 6 no plan
"""


def _need(task: str) -> dict | None:
    plan = plan_model.load(task)
    if plan is None:
        print("plan: no plan", file=sys.stderr)
    return plan


def _write_sink(sink, text: str) -> None:
    try:
        sink.write(text)
    except UnicodeEncodeError:
        enc = getattr(sink, "encoding", None) or "ascii"
        try:
            safe = text.encode(enc, "replace").decode(enc, "replace")
        except LookupError:
            safe = text.encode("ascii", "replace").decode("ascii")
        sink.write(safe)


def _write(text: str, out: str | None) -> int:
    if not out:
        _write_sink(sys.stdout, text)
        return 0
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return 0


def _create(task: str, source: str, markdown: str, goal: str, triage: str, *, replace: bool = False) -> int:
    if plan_model.plan_path(task).is_file():
        existing = plan_model.load(task)
        steps_ex = list((existing or {}).get("steps") or [])
        existing_terminal = bool(
            steps_ex and all(s.get("status") in plan_model.TERMINAL_STATUSES for s in steps_ex)
        )
        only_autoseed = bool(
            steps_ex and all(str(s.get("intent") or "") == "autoseeded" for s in steps_ex if not str(s.get("id") or "").startswith("dlg-"))
            and any(str(s.get("intent") or "") == "autoseeded" for s in steps_ex)
        )
        if replace or existing_terminal or only_autoseed:
            plan_model.reset_plan(task)
        else:
            raise plan_model.PlanError(["plan exists"])
    if markdown:
        explanation, steps = plan_model.parse_markdown(Path(markdown).read_text(encoding="utf-8"))
        plan = plan_model.fresh_plan(task, steps, goal=goal, explanation=explanation, triage=triage)
    else:
        payload = json.loads(Path(source).read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise plan_model.PlanError(["plan must be an object"])
        payload["schema"] = plan_model.SCHEMA
        payload["task"] = task
        if goal:
            payload["goal"] = goal
        steps = payload.get("steps") or []
        count = len(steps) if isinstance(steps, list) else 0
        required = triage.strip().casefold() == "public-contract" or count >= 3
        payload["revision"] = 1
        payload["approval"] = plan_model._approval_for(required)
        payload["walkthrough"] = None
        plan = plan_model.normalize(payload)
    plan_model.save(plan)
    plan_model.seed_ledger(plan)
    proj = plan_model._resolve_projection_base(None)
    plan_model.emit_reflection_plan_epoch(task, root=proj)
    try:
        plan_model.bind_active_task(task, root=proj)
    except (OSError, plan_model.PlanError):
        pass
    return 0


def _comments(specs: list[str], plan: dict) -> list[dict]:
    comments = []
    known = {step["id"] for step in plan["steps"]}
    for spec in specs:
        if ":" not in spec:
            raise plan_model.PlanError([f"comment must be STEP:TEXT: {spec}"])
        step, text = spec.split(":", 1)
        step, text = step.strip(), text.strip()
        if not step or not text:
            raise plan_model.PlanError(["comment must be STEP:TEXT"])
        if step not in known:
            raise plan_model.PlanError([f"unknown step: {step}"])
        comments.append({"step": step, "text": plan_model.collapse(text)})
    return comments


def _scope_tier(triage: str) -> str:
    label = " ".join(triage.strip().casefold().replace("_", " ").replace("-", " ").replace("/", " ").split())
    words = set(label.split())
    if not label or words <= {"trivial", "one", "file", "reversible"} or label.startswith("trivial"):
        return "trivial"
    if "scoped" in words:
        return "scoped"
    if words & {"big", "vague", "contract"}:
        return "big"
    return ""


def materialize_after_scope(
    task: str,
    steps: list,
    *,
    triage: str,
    files: list[str] | None = None,
    goal: str = "",
) -> int:
    """Write a scoped or big plan through plan new. A trivial one-file task writes nothing."""
    tier = _scope_tier(triage)
    one_file = files is not None and len(files) <= 1
    if tier == "trivial" or (one_file and tier not in {"scoped", "big"}):
        return 0
    if tier not in {"scoped", "big"} or len(steps) < 2:
        return 0
    titles: list[str] = []
    for step in steps:
        if isinstance(step, dict):
            titles.append(str(step.get("title") or step.get("content") or ""))
        else:
            titles.append(str(step))
    import tempfile

    handle = tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8")
    path = Path(handle.name)
    try:
        handle.write("".join(f"- [ ] {title}\n" for title in titles))
        handle.close()
        argv = ["new", task, "--from-md", str(path)]
        if goal:
            argv.extend(["--goal", goal])
        if triage:
            argv.extend(["--triage", triage])
        return main(argv)
    finally:
        path.unlink(missing_ok=True)


def _own_session_task_name(sid: str, *, terminal_key: str = "", root: Path | None = None) -> str:
    return plan_model._sticky_mod().session_plan_slug(sid, terminal_key=terminal_key, root=root)


def latest_active_task(
    *,
    root: Path | None = None,
    session_id: str = "",
    terminal_key: str = "",
) -> str | None:
    """Bound session/terminal task when active registry exists, else newest non-foreign open plan."""
    clean_sid = plan_model.unwrap_session_id(session_id)
    active = plan_model.read_active_session(root=root, session_id=clean_sid, terminal_key=terminal_key)
    if active is not None:
        bound = str(active.get("task") or "").strip()
        if not bound:
            return None
        if plan_model.task_ledger.NAME_RE.match(bound):
            sticky = plan_model._sticky_mod()
            pfile = plan_model.plan_path(bound)
            if pfile.is_file() and sticky.plan_matches_root(pfile.parent, bound, root):
                return bound
            if root is not None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
                local = plan_model._state_dir_for(Path(root)) / "tasks" / f"{bound}.plan.json"
                if local.is_file() and sticky.plan_matches_root(local.parent, bound, root):
                    return bound
        return None
    scan_dirs = [plan_model.task_ledger.tasks_root()]
    if root is not None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
        local_dir = plan_model._state_dir_for(Path(root)) / "tasks"
        if local_dir not in scan_dirs:
            scan_dirs.append(local_dir)
    paths: list[Path] = []
    for tdir in scan_dirs:
        if tdir.is_dir():
            paths.extend(path for path in tdir.glob("*.plan.json") if path.is_file())
    if not paths:
        return None
    foreign = plan_model.foreign_bound_tasks(root=root, session_id=clean_sid, terminal_key=terminal_key)
    explicit_tkey = str(terminal_key or "").strip()
    sid = clean_sid or ("" if explicit_tkey else plan_model.unwrap_session_id(plan_model.user_paths.resolve_env_session_id()))
    own_sess = _own_session_task_name(sid, terminal_key=explicit_tkey, root=root)
    sticky = plan_model._sticky_mod()
    paths.sort(key=lambda path: (path.stat().st_mtime, path.name), reverse=True)
    fallback = None
    seen_tasks: set[str] = set()
    for path in paths:
        task = path.name[: -len(".plan.json")]
        if task in seen_tasks or not plan_model.task_ledger.NAME_RE.match(task):
            continue
        seen_tasks.add(task)
        if not sticky.plan_matches_root(path.parent, task, root):
            continue
        if task in foreign:
            continue
        if sid and task.startswith(("session-", "win-")) and task != own_sess:
            continue
        if fallback is None:
            fallback = task
        try:
            plan = plan_model._load_from_dir(task, path.parent)
        except (OSError, plan_model.PlanError):
            continue
        if plan and any(step.get("status") not in plan_model.TERMINAL_STATUSES for step in plan.get("steps") or []):
            return task
    return fallback


def _watch_mtimes(
    current: str,
    *,
    latest: bool,
    root: Path | None = None,
    terminal_key: str = "",
    session_id: str = "",
) -> tuple[int, int, int]:
    """Snapshot plan file, tasks root, and active-session mtimes for fast tty watch redraws."""
    plan_ns = 0
    root_ns = 0
    session_ns = 0
    local_tasks = (
        plan_model._state_dir_for(Path(root)) / "tasks"
        if (root is not None and not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip())
        else None
    )
    if current:
        for candidate in (
            plan_model.plan_path(current),
            *(
                [local_tasks / f"{current}.plan.json", local_tasks / f"{current}.jsonl"]
                if local_tasks is not None
                else []
            ),
            plan_model.task_ledger.ledger(current),
        ):
            try:
                ns = candidate.stat().st_mtime_ns
                if ns > plan_ns:
                    plan_ns = ns
            except (OSError, ValueError):
                continue
    if latest:
        for tdir in (plan_model.task_ledger.tasks_root(), *([local_tasks] if local_tasks is not None else [])):
            try:
                ns = tdir.stat().st_mtime_ns
                if ns > root_ns:
                    root_ns = ns
            except OSError:
                continue
        session_ns = plan_model.active_state_mtime_ns(root=root, session_id=session_id, terminal_key=terminal_key)
    return (plan_ns, root_ns, session_ns)


def _sleep_watch(
    poll_s: float,
    *,
    current: str,
    latest: bool,
    is_tty: bool,
    sleep,
    root: Path | None = None,
    wake=None,
    terminal_key: str = "",
    session_id: str = "",
) -> None:
    if is_tty and wake is not None and sleep is time.sleep:
        base, rem = _watch_mtimes(current, latest=latest, root=root, terminal_key=terminal_key, session_id=session_id), poll_s
        while rem > 0:
            st = min(rem, 0.1)
            woke = wake(st)
            if not woke and getattr(getattr(wake, "__self__", None), "fd", -1) is None:
                time.sleep(st)
            if woke or _watch_mtimes(current, latest=latest, root=root, terminal_key=terminal_key, session_id=session_id) != base:
                return
            rem -= st
        return
    if not is_tty or sleep is not time.sleep or poll_s <= 0.5:
        sleep(poll_s)
        return
    baseline = _watch_mtimes(current, latest=latest, root=root, terminal_key=terminal_key, session_id=session_id)
    remaining = poll_s
    while remaining > 0:
        step = min(remaining, 0.5)
        sleep(step)
        remaining -= step
        if _watch_mtimes(current, latest=latest, root=root, terminal_key=terminal_key, session_id=session_id) != baseline:
            return


def _plan_elapsed_seconds(plan: dict | None, fallback_started: float, now_mono: float) -> float:
    if isinstance(plan, dict):
        started = plan.get("startedAt") or plan.get("createdAt")
        if isinstance(started, (int, float)) and not isinstance(started, bool) and started > 0:
            completed = plan.get("completedAt")
            steps = plan.get("steps") or []
            all_done = bool(steps) and all(s.get("status") in plan_model.TERMINAL_STATUSES for s in steps)
            if all_done and isinstance(completed, (int, float)) and not isinstance(completed, bool) and completed >= started:
                return max(0.0, float(completed) - float(started))
            return max(0.0, time.time() - float(started))
    return max(0.0, now_mono - fallback_started)


_RIGHT_BORDER_RE = re.compile(r"^(.*?)([│|╮┐╯┘+])(\x1b\[0m)?\Z", re.DOTALL)
_SGR_FIND_RE = re.compile(r"\x1b\[[0-9;]*m")


def _anchor_tty_line(ln: str, row: int, col_start: int = 1, width: int | None = None, *, clear_row: bool = True) -> str:
    w = width if width is not None else plan_render.display_width(ln)
    end_col = col_start + max(1, w) - 1
    lead = f"\033[{row};{col_start}H" + ("\033[2K" if clear_row else "")
    m = _RIGHT_BORDER_RE.match(ln) if w >= 2 else None
    if not m:
        return f"{lead}{ln}"
    prefix, border_ch, tail_rst = m.group(1), m.group(2), m.group(3) or ""
    if tail_rst:
        after_rst = prefix.rsplit("\x1b[0m", 1)[-1]
        b_sgr = "".join(_SGR_FIND_RE.findall(after_rst))
        rborder = f"{b_sgr}{border_ch}\x1b[0m"
        body = f"{prefix}\x1b[0m"
    else:
        rborder = border_ch
        body = prefix
    return f"{lead}{body}\033[{row};{end_col}H\033[0K{rborder}"


def _restore_terminal(sink, *, alt_entered: bool) -> None:
    if not alt_entered:
        return
    try:
        sink.write("\033[?7h\033[?25h\033[?1049l")
        sink.flush()
    except OSError:
        pass


def _format_tty_frame(
    raw_frame: str,
    *,
    full_clear: bool,
    max_lines: int | None,
    term_rows: int | None = None,
) -> str:
    lines = raw_frame.rstrip("\n").splitlines()
    if max_lines is not None and max_lines > 0:
        lines = lines[:max_lines]
    prefix = "\033[?2026h\033[2J\033[H\033[?7l" if full_clear else "\033[?2026h\033[H\033[?7l"
    if not lines:
        return f"{prefix}\033[2K\033[J\033[1;1H\033[?7h\033[?2026l"
    parts = [_anchor_tty_line(ln, idx) for idx, ln in enumerate(lines, start=1)]
    if term_rows is None or len(lines) < term_rows:
        parts.append(f"\033[{len(lines) + 1};1H\033[J")
    return f"{prefix}{''.join(parts)}\033[1;1H\033[?7h\033[?2026l"


def watch_task(
    task: str,
    *,
    is_tty: bool = False,
    poll_s: float = 1.0,
    sleep=time.sleep,
    out=None,
    on_wait=None,
    max_loops: int | None = None,
    caps=None,
    latest: bool = False,
    sentinel_key: str | None = None,
    session_id: str = "",
    project: Path | None = None,
    alt_screen: bool = True,
    input_provider=None,
) -> int:
    sink = out if out is not None else sys.stdout
    fixed_explicit_caps = caps is not None
    chosen = caps if fixed_explicit_caps else (plan_render.caps_for(sink) if is_tty else plan_render.fixed_caps(unicode=False, width=80, tty=False))
    previous = None
    loops = 0
    announced = False
    current = task
    root = plan_model._resolve_projection_base(project)
    eff_sid = plan_model.unwrap_session_id(session_id)
    eff_key = (sentinel_key if sentinel_key is not None else plan_pane._window_key(os.environ, root)) or ""
    sentinel_token = eff_key or "local"
    cached_key: tuple[str, tuple[int, int, int]] | None = None
    cached_plan: dict | None = None
    owned = False
    started_at = time.monotonic()
    plan_started_mono = started_at
    last_draw = 0.0
    last_heartbeat = 0.0
    last_geom = (0, 0)
    alt_entered = False
    winch_fired = [False]
    input_dirty = [False]
    old_handlers: list[tuple[int, object]] = []

    wt = plan_pane._WatchTty(sink, is_tty and alt_screen, input_provider, root, sentinel_key=eff_key or None)

    def _on_exit_signal(_signum=None, _frame=None) -> None:
        wt.close()
        _restore_terminal(sink, alt_entered=alt_entered)
        if owned:
            _cleanup_sentinel(root, sentinel_token)
        raise SystemExit(0)

    def _on_winch(_signum=None, _frame=None) -> None:
        winch_fired[0] = True
        if hasattr(plan_pane, "invalidate_tmux_width_cache"):
            plan_pane.invalidate_tmux_width_cache()

    if is_tty and alt_screen:
        try:
            sink.write("\033[?1049h\033[?25l" + wt.enter_seq)
            sink.flush()
            alt_entered = True
            atexit.register(lambda: (wt.close(), _restore_terminal(sink, alt_entered=True)))
        except OSError:
            alt_entered = False

    if latest:
        try:
            plan_pane.write_watch_sentinel(root, sentinel_token)
            owned = True
        except OSError:
            owned = False
        if owned:
            atexit.register(plan_pane.clear_watch_sentinel, root, sentinel_token)

    for sig_name in ("SIGTERM", "SIGINT", "SIGHUP", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is None:
            continue
        try:
            old_handlers.append((sig, signal.getsignal(sig)))
            signal.signal(sig, _on_exit_signal)
        except (OSError, ValueError):
            pass
    winch = getattr(signal, "SIGWINCH", None)
    if winch is not None and is_tty:
        try:
            old_handlers.append((winch, signal.getsignal(winch)))
            signal.signal(winch, _on_winch)
        except (OSError, ValueError):
            pass

    try:
        while True:
            if is_tty and loops > 0 and input_provider is None and wt.poll(10, input_dirty):
                return 0
            cur_mtimes = _watch_mtimes(current, latest=latest, root=root, terminal_key=eff_key, session_id=eff_sid)
            if cached_key == (current, cur_mtimes) and loops > 0 and max_loops is None:
                plan = cached_plan
            else:
                if latest:
                    found = latest_active_task(root=root, session_id=eff_sid, terminal_key=eff_key)
                    if found != current:
                        previous = None
                        announced = False
                        plan_started_mono = time.monotonic()
                    current = found or ""
                    cur_mtimes = _watch_mtimes(current, latest=latest, root=root, terminal_key=eff_key, session_id=eff_sid)
                plan = None
                if current:
                    try:
                        plan = plan_model.load(current)
                    except (OSError, plan_model.PlanError):
                        plan = None
                    if not os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip():
                        local_tasks = plan_model._state_dir_for(root) / "tasks"
                        local_file = local_tasks / f"{current}.plan.json"
                        global_file = plan_model.plan_path(current)
                        use_local = plan is None and local_file.is_file()
                        if not use_local and local_file.is_file() and global_file.is_file():
                            try:
                                lmax = max(
                                    local_file.stat().st_mtime_ns,
                                    (local_tasks / f"{current}.jsonl").stat().st_mtime_ns if (local_tasks / f"{current}.jsonl").is_file() else 0,
                                )
                                gledger = plan_model.task_ledger.ledger(current)
                                gmax = max(global_file.stat().st_mtime_ns, gledger.stat().st_mtime_ns if gledger.is_file() else 0)
                                use_local = lmax > gmax
                            except OSError:
                                use_local = False
                        if use_local:
                            try:
                                plan = plan_model._load_from_dir(current, local_tasks)
                            except (OSError, plan_model.PlanError):
                                pass
                cached_key = (current, cur_mtimes)
                cached_plan = plan
            now = time.monotonic()
            if owned and now - last_heartbeat >= 5.0:
                try:
                    plan_pane.touch_watch_heartbeat(root, sentinel_token)
                except OSError:
                    pass
                last_heartbeat = now

            if is_tty:
                lw, term_lines = plan_render.live_terminal_size(sink, (int(getattr(chosen, "width", 80) or 80), 24))
                if not fixed_explicit_caps:
                    if loops == 0 or winch_fired[0]:
                        chosen = plan_render.caps_for(sink)
                    elif max(20, lw) != chosen.width:
                        chosen = plan_render.ce_ui.Capabilities(
                            tty=chosen.tty,
                            cursor=chosen.cursor,
                            color=chosen.color,
                            unicode=chosen.unicode,
                            hyperlinks=chosen.hyperlinks,
                            width=max(20, lw),
                        )
                max_rows = max(5, term_lines - 1) if term_lines >= 6 else max(4, term_lines)
                cur_geom = (int(getattr(chosen, "width", 80) or 80), int(term_lines))
                geom_changed = (last_geom != (0, 0) and cur_geom != last_geom) or winch_fired[0]
                force_resize = geom_changed or input_dirty[0]
                winch_fired[0] = False
                input_dirty[0] = False
            else:
                term_lines = None
                max_rows = None
                cur_geom = (80, 24)
                geom_changed = False
                force_resize = False

            if plan is None:
                if not latest:
                    print("plan: no plan", file=sys.stderr)
                    return 6
                tick = bool(is_tty and (force_resize or now - last_draw >= 5))
                if is_tty:
                    if not announced or tick:
                        active_sess = plan_model.read_active_session(root=root, session_id=eff_sid, terminal_key=eff_key) or {}
                        frame = plan_render.render_empty_tui(
                            chosen,
                            session_id=str(active_sess.get("sessionId") or ""),
                            elapsed_seconds=max(0.0, now - started_at),
                        )
                        _write_sink(sink, _format_tty_frame(frame, full_clear=geom_changed, max_lines=max_rows, term_rows=term_lines))
                        sink.flush()
                        announced = True
                        last_draw = now
                        last_geom = cur_geom
                elif not announced:
                    sink.write("Waiting for active ChaosEngine plan...\n")
                    sink.flush()
                    announced = True
            else:
                signature = (
                    str(plan.get("goal") or ""),
                    int(plan.get("revision") or 1),
                    tuple(
                        (step["id"], step["title"], step["status"], step.get("activeText") or "", step.get("note") or "")
                        for step in plan["steps"]
                    ),
                )
                active = any(step["status"] == "in_progress" for step in plan["steps"])
                tick = bool(is_tty and (force_resize or (active and now - last_draw >= 5)))
                if signature != previous or tick:
                    done, total = plan_model.progress(plan)
                    if is_tty:
                        elapsed = _plan_elapsed_seconds(plan, plan_started_mono, now)
                        frame = plan_render.render_tui(
                            plan,
                            chosen,
                            elapsed_seconds=elapsed,
                            max_rows=max_rows,
                            scroll_offset=wt.off,
                            auto_follow=wt.fol,
                        )
                        wt.sync_frame(frame)
                        _write_sink(sink, _format_tty_frame(frame, full_clear=geom_changed, max_lines=max_rows, term_rows=term_lines))
                        last_geom = cur_geom
                    elif previous is None:
                        sink.write(f"{done}/{total} done\n")
                    else:
                        prior = {item[0]: item for item in previous[2]}
                        for item in signature[2]:
                            if prior.get(item[0]) != item:
                                sink.write(f"{item[0]} {item[2]} {done}/{total} done\n")
                    sink.flush()
                    previous = signature
                    last_draw = now
                if not latest and all(step["status"] in plan_model.TERMINAL_STATUSES for step in plan["steps"]):
                    return 0
            if is_tty and input_provider is not None and (max_loops is None or loops < max_loops) and wt.poll(max_rows or 12, input_dirty):
                return 0
            if max_loops is not None and loops >= max_loops:
                return 0
            loops += 1
            if on_wait is not None:
                on_wait()
            try:
                _sleep_watch(
                    poll_s,
                    current=current,
                    latest=latest,
                    is_tty=is_tty,
                    sleep=sleep,
                    root=root,
                    wake=wt.wake,
                    terminal_key=eff_key,
                    session_id=eff_sid,
                )
            except KeyboardInterrupt:
                return 0
    finally:
        wt.close()
        _restore_terminal(sink, alt_entered=alt_entered)
        if owned:
            _cleanup_sentinel(root, sentinel_token)
        for sig, old in old_handlers:
            try:
                signal.signal(sig, old)
            except (OSError, ValueError):
                pass


def _cleanup_sentinel(root: Path, key: str | None = None) -> None:
    try:
        plan_pane.clear_watch_sentinel(root, key)
    except OSError:
        return


def _cmd_new(ns: argparse.Namespace) -> int:
    if bool(ns.source) == bool(ns.markdown):
        print(USAGE, end="", file=sys.stderr)
        return 2
    return _create(
        ns.task,
        ns.source or "",
        ns.markdown or "",
        ns.goal or "",
        ns.triage or "",
        replace=bool(getattr(ns, "replace", False)),
    )


def _cmd_clear(ns: argparse.Namespace) -> int:
    task = ns.task or latest_active_task()
    if not task and plan_model.plan_path("session").is_file():
        task = "session"
    if task:
        plan_model.reset_plan(task)
    return 0


def _cmd_show(ns: argparse.Namespace) -> int:
    plan = _need(ns.task)
    if plan is None:
        return 6
    text = plan_render.render(plan, ns.format, caps=plan_render.caps_for(sys.stdout), pr_section=ns.pr_section)
    return _write(text, ns.out)


def _cmd_step(ns: argparse.Namespace) -> int:
    plan = _need(ns.task)
    if plan is None:
        return 6
    plan_model.set_status(
        plan,
        ns.step,
        ns.status,
        evidence=list(ns.evidence or []),
        note=ns.note,
        root=Path.cwd(),
    )
    plan_model.save(plan)
    plan_sticky.after_change(plan, root=Path.cwd())
    return 0


def _cmd_edit(ns: argparse.Namespace) -> int:
    plan = _need(ns.task)
    if plan is None:
        return 6
    ops = [ns.add, ns.remove, ns.move, ns.retitle]
    if sum(item is not None for item in ops) != 1:
        print(USAGE, end="", file=sys.stderr)
        return 2
    if ns.move is not None and not ns.after:
        print("plan: move needs --after", file=sys.stderr)
        return 2
    if ns.add is not None:
        plan_model.add_step(plan, " ".join(ns.add), after=ns.after or "")
    elif ns.remove is not None:
        plan_model.remove_step(plan, ns.remove)
    elif ns.move is not None:
        plan_model.move_step(plan, ns.move, ns.after)
    else:
        if len(ns.retitle) < 2:
            print("plan: retitle needs ID and TEXT", file=sys.stderr)
            return 2
        plan_model.retitle_step(plan, ns.retitle[0], " ".join(ns.retitle[1:]))
    plan_model.save(plan)
    plan_sticky.after_change(plan, root=Path.cwd())
    return 0


def _cmd_approve(ns: argparse.Namespace) -> int:
    if not ns.task:
        print(USAGE, end="", file=sys.stderr)
        return 2
    plan = _need(ns.task)
    if plan is None:
        return 6
    if ns.request_code:
        code = plan_gate.request_approval_code(ns.task, int(plan["revision"]))
        print(
            f"plan-approve-code: {code} (one use, {plan_gate.CODE_TTL // 60} min, "
            f"task {ns.task} revision {plan['revision']}). "
            "Ask the owner to paste it back. A code relayed by an agent is not approval."
        )
        return 0
    comments = _comments(list(ns.comment or []), plan) if ns.comment else None
    code, message = plan_gate.approve(ns.task, code=ns.code or "", ref=ns.ref or "", comments=comments)
    if code != 0:
        print(f"plan: {message}", file=sys.stderr)
    return code


def _cmd_stop(ns: argparse.Namespace) -> int:
    code, message = plan_gate.stop(ns.task)
    if code != 0:
        print(f"plan: {message}", file=sys.stderr)
    return code


def _cmd_gate(ns: argparse.Namespace) -> int:
    code = plan_gate.gate(ns.task)
    labels = {0: "approved", 4: "awaiting", 5: "stopped", 6: "no plan"}
    print(labels.get(code, str(code)))
    if code == 0:
        cwd = Path.cwd()
        active_sid = plan_model.user_paths.resolve_env_session_id()
        if not active_sid:
            active_doc = plan_model.read_active_session(root=cwd)
            if isinstance(active_doc, dict):
                active_sid = str(active_doc.get("sessionId") or "").strip()
        if active_sid:
            try:
                from runtime import architect_intake as _ai
            except ImportError:
                import architect_intake as _ai  # type: ignore[no-redef]
            if _ai.marked(cwd, active_sid) and not _ai.approved_for_session(active_sid, project=cwd):
                detail = _ai.intake_mismatch_detail(active_sid, project=cwd)
                print(
                    f"plan: warning: `{ns.task}` is approved, but active session intake remains unapproved{detail}",
                    file=sys.stderr,
                )
    return code


def _cmd_watch(ns: argparse.Namespace) -> int:
    if not ns.latest and not ns.task:
        print(USAGE, end="", file=sys.stderr)
        return 2
    proj_raw = getattr(ns, "project", None)
    proj_path = Path(proj_raw) if proj_raw else None
    if proj_path is not None and proj_path.is_dir():
        try:
            os.chdir(proj_path)
        except OSError:
            pass
    tty = bool(getattr(sys.stdout, "isatty", lambda: False)())
    return watch_task(
        ns.task or "",
        latest=bool(ns.latest),
        sentinel_key=ns.sentinel_key,
        session_id=getattr(ns, "session_id", "") or "",
        project=proj_path,
        is_tty=tty,
        caps=None,
        poll_s=1.0,
        alt_screen=not bool(getattr(ns, "no_alt_screen", False)),
    )


def _cmd_walk(ns: argparse.Namespace) -> int:
    plan = _need(ns.task)
    if plan is None:
        return 6
    root = Path.cwd()
    if ns.format == "html":
        text = plan_render.render_walkthrough_html(plan, root)
        default = "walkthrough.html"
    else:
        text = plan_render.render_walkthrough_md(plan, root)
        default = "walkthrough.md"
    target = ns.out or default
    code = _write(text, target)
    plan["walkthrough"] = target
    plan_model.save(plan)
    return code


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tool.py plan", add_help=True)
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new")
    new.add_argument("task")
    new.add_argument("--from", dest="source")
    new.add_argument("--from-md", dest="markdown")
    new.add_argument("--goal", default="")
    new.add_argument("--triage", default="")
    new.add_argument("--replace", action="store_true")
    new.set_defaults(func=_cmd_new)
    clear = sub.add_parser("clear")
    clear.add_argument("task", nargs="?")
    clear.set_defaults(func=_cmd_clear)
    show = sub.add_parser("show")
    show.add_argument("task")
    show.add_argument("--format", default="term", choices=("term", "md", "mermaid", "html", "json", "compact"))
    show.add_argument("--out")
    show.add_argument("--pr-section", action="store_true")
    show.set_defaults(func=_cmd_show)
    step = sub.add_parser("step")
    step.add_argument("task")
    step.add_argument("step")
    step.add_argument("--status", required=True)
    step.add_argument("--evidence", action="append", default=[])
    step.add_argument("--note", default=None)
    step.set_defaults(func=_cmd_step)
    edit = sub.add_parser("edit")
    edit.add_argument("task")
    edit.add_argument("--add", nargs="+")
    edit.add_argument("--remove")
    edit.add_argument("--move")
    edit.add_argument("--after", default="")
    edit.add_argument("--retitle", nargs="+")
    edit.set_defaults(func=_cmd_edit)
    approve = sub.add_parser("approve")
    approve.add_argument("task")
    approve.add_argument("--comment", action="append", default=[])
    approve.add_argument("--code", default="")
    approve.add_argument("--ref", default="")
    approve.add_argument("--request-code", action="store_true")
    approve.set_defaults(func=_cmd_approve)
    stop = sub.add_parser("stop")
    stop.add_argument("task")
    stop.set_defaults(func=_cmd_stop)
    gate = sub.add_parser("gate")
    gate.add_argument("task")
    gate.set_defaults(func=_cmd_gate)
    watch = sub.add_parser("watch")
    watch.add_argument("task", nargs="?")
    watch.add_argument("--latest", action="store_true")
    watch.add_argument("--sentinel-key", default=None)
    watch.add_argument("--session-id", default="")
    watch.add_argument("--project", default=None)
    watch.add_argument("--no-alt-screen", action="store_true")
    watch.set_defaults(func=_cmd_watch)
    walk = sub.add_parser("walkthrough")
    walk.add_argument("task")
    walk.add_argument("--format", default="md", choices=("md", "html"))
    walk.add_argument("--out")
    walk.set_defaults(func=_cmd_walk)
    return parser


def _configure_utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_streams()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(USAGE, end="", file=sys.stderr)
        return 2
    if argv[0] in {"-h", "--help", "help"}:
        print(USAGE, end="")
        return 0
    if argv[0] in {"open", "reopen", "pane"}:
        return plan_pane.cli_open_or_pane(argv, USAGE, watch_task)
    parser = _parser()
    try:
        ns = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    try:
        return int(ns.func(ns))
    except plan_model.PlanError as exc:
        for item in exc.errors:
            print(f"plan: {item}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f"plan: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"plan: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
