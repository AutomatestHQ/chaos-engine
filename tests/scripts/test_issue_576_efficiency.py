"""Issue 576: local health, writer budget, duplicate tasks, read hints, store yield."""

from __future__ import annotations

import importlib.util
import io
import json
import socket
import subprocess
import sys
import time
import types
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DISPATCH_PATH = ROOT / "harness/skills/local-agency/scripts/dispatch.py"
RUNTIME = ROOT / "harness/runtime"
HOOKS = ROOT / "harness/hooks"

PHRASES = ("Fix offline pytest path", "Fix shims and eval paths", "Fix Windows installer binding", )

LAUNCH_BRIEF = """Goal
ship the slice
File scope
notes.txt
Preserve
existing behavior
Acceptance
the check passes
Test command
true
Stop
when the check fails
FILES notes.txt
VERIFY true
"""

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

dispatch = _load("ce_dispatch_576", DISPATCH_PATH)
pr_watch = _load("ce_pr_watch_576", RUNTIME / "pr_watch.py")
delegation_receipt = _load("ce_delegation_receipt_576", RUNTIME / "delegation_receipt.py")
orchestrator_state = _load("ce_orchestrator_state_576", RUNTIME / "orchestrator_state.py")
read_dedupe = _load("ce_read_dedupe_576", HOOKS / "read_dedupe.py")
stores = _load("ce_stores_576", RUNTIME / "stores.py")

def _brief(root: Path, text: str) -> Path:
    path = root / "brief.md"
    path.write_text(text, encoding="utf-8")
    return path

def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)

def test_throttled_or_swap_selects_paid_and_healthy_stays_local(monkeypatch) -> None:
    def blocked(*_args, **_kwargs):
        raise AssertionError("network")

    monkeypatch.setattr(socket, "create_connection", blocked)
    started = time.monotonic()
    throttled = dispatch.select_writer_rung({"generation_tok_s": 4, "benchmark_tok_s": 26, "swap_free": 0.8})
    low_swap = dispatch.select_writer_rung({"generation_tok_s": 26, "benchmark_tok_s": 26, "swap_free": 0.09})
    healthy = dispatch.select_writer_rung({"generation_tok_s": 26, "benchmark_tok_s": 26, "swap_free": 0.5})
    assert time.monotonic() - started < 5
    assert throttled["rung"] == "paid"
    assert "local-degraded" in throttled["log"]
    assert "4" in throttled["log"]
    assert low_swap["rung"] == "paid"
    assert "local-degraded" in low_swap["log"]
    assert "0.09" in low_swap["log"]
    assert healthy["rung"] == "local"
    assert "local-degraded" not in healthy["log"]

def test_degraded_launch_logs_and_does_not_probe_local(tmp_path, monkeypatch, capsys) -> None:
    def boom(*_args, **_kwargs):
        raise AssertionError("local probe")

    monkeypatch.setattr(dispatch, "resolve_local", boom)
    monkeypatch.setenv("CHAOS_ENGINE_WRITER_HEALTH", json.dumps({"generation_tok_s": 4, "benchmark_tok_s": 26, "swap_free": 0.8}), )
    brief = _brief(tmp_path, LAUNCH_BRIEF)
    code = dispatch.main(["launch", "--brief", str(brief), "--worktree", str(tmp_path)])
    captured = capsys.readouterr()
    assert code == 0
    assert "local-degraded" in captured.out
    assert "4" in captured.out
    assert not (tmp_path / ".chaos-engine-state" / "writers").exists()

def test_budget_stop_keeps_partial_diff_and_is_not_failed(tmp_path) -> None:
    assert dispatch.NO_DIFF_SECONDS == 8 * 60
    assert dispatch.writer_outcome(no_diff_for=8 * 60, elapsed=1) == "budget-stop"
    assert dispatch.writer_outcome(no_diff_for=0, elapsed=10 * 60) == "budget-stop"
    assert dispatch.writer_outcome(no_diff_for=1, elapsed=1) == ""
    assert dispatch.writer_outcome(no_diff_for=8 * 60, elapsed=1) != "failed"

    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    target = tmp_path / "notes.txt"
    target.write_text("base\n", encoding="utf-8")
    _git(tmp_path, "add", "notes.txt")
    _git(tmp_path, "commit", "-m", "base")
    target.write_text("base\npartial\n", encoding="utf-8")
    state = tmp_path / ".chaos-engine-state" / "writers" / "writer1"
    state.mkdir(parents=True)
    proc = subprocess.Popen(["sleep", "30"], start_new_session=True)
    (state / "pid").write_text(str(proc.pid), encoding="utf-8")
    try:
        code = dispatch.main(["wait", "writer1", "--worktree", str(tmp_path), "--no-diff-seconds", "0.2", "--budget-seconds", "30", "--stall-seconds", "30", ])
    finally:
        proc.kill()
        proc.wait(timeout=5)
    assert code == 0
    verdict = json.loads((state / "verdict.json").read_text(encoding="utf-8"))
    assert verdict["outcome"] == "budget-stop"
    assert verdict["failed"] is False
    assert verdict["outcome"] != "failed"
    assert "notes.txt" in verdict["files_changed"]
    assert target.read_text(encoding="utf-8") == "base\npartial\n"
    assert "notes.txt" in verdict["diffstat"]

def test_duplicate_launch_names_the_first_id(tmp_path, capsys) -> None:
    for phrase in PHRASES:
        assert dispatch.claim_task_launch(tmp_path, "576", "installer", phrase, phrase) is None
        refusal = dispatch.claim_task_launch(tmp_path, "576", "installer", phrase, "second")
        assert refusal is not None
        assert phrase in refusal
    folded = dispatch.claim_task_launch(tmp_path, "576", "installer", "Fix   OFFLINE   pytest path", "third")
    assert folded is not None
    assert "Fix offline pytest path" in folded
    assert dispatch.claim_task_launch(tmp_path, "576", "other-slice", PHRASES[0], "slice-b") is None

    brief = _brief(tmp_path, LAUNCH_BRIEF)
    first = dispatch.main(["launch", "--brief", str(brief), "--worktree", str(tmp_path), "--writer", "/bin/true", "--issue", "576", "--slice", "cli", "--description", PHRASES[0], ])
    first_out = capsys.readouterr()
    assert first == 0, first_out.err
    first_id = first_out.out.strip().splitlines()[-1]
    second = dispatch.main(["launch", "--brief", str(brief), "--worktree", str(tmp_path), "--writer", "/bin/true", "--issue", "576", "--slice", "cli", "--description", PHRASES[0], ])
    second_out = capsys.readouterr()
    assert second == 2
    assert first_id in second_out.err

def test_poll_every_n_seconds_is_rejected(tmp_path, capsys) -> None:
    assert dispatch.delegate_prompt_error("poll every 30 seconds") == "rejected: poll every N seconds"
    assert dispatch.delegate_prompt_error("poll every N seconds") == "rejected: poll every N seconds"
    brief = _brief(tmp_path, "Watch the run and poll every 30 seconds\n")
    code = dispatch.main(["launch", "--brief", str(brief), "--worktree", str(tmp_path), "--writer", "/bin/true"])
    captured = capsys.readouterr()
    assert code == 2
    assert "poll every N seconds" in captured.err

def test_launch_brief_states_remaining_new_files(tmp_path, monkeypatch, capsys) -> None:
    fake = types.ModuleType("file_budget")
    fake.remaining_new_files = lambda root: 2
    monkeypatch.setitem(sys.modules, "file_budget", fake)
    brief = _brief(tmp_path, LAUNCH_BRIEF)
    code = dispatch.main(["launch", "--brief", str(brief), "--worktree", str(tmp_path), "--writer", "/bin/true", "--issue", "576"])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    stored = list((tmp_path / ".chaos-engine-state" / "writers").glob("*/brief.md"))
    assert stored
    assert "new files allowed: 2" in stored[0].read_text(encoding="utf-8").splitlines()

def test_launch_works_when_file_budget_is_absent(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.delitem(sys.modules, "file_budget", raising=False)
    real_import = __import__

    def blocked(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "file_budget":
            raise ImportError("file_budget is owned by another stream")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr("builtins.__import__", blocked)
    brief = _brief(tmp_path, LAUNCH_BRIEF)
    code = dispatch.main(["launch", "--brief", str(brief), "--worktree", str(tmp_path), "--writer", "/bin/true", "--issue", "577"])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    stored = list((tmp_path / ".chaos-engine-state" / "writers").glob("*/brief.md"))
    assert stored
    assert not any(line.startswith("new files allowed:") for line in stored[0].read_text(encoding="utf-8").splitlines())

def test_third_overlapping_read_hints_and_write_clears(tmp_path) -> None:
    path = "pkg/notes.py"
    assert read_dedupe.observe(tmp_path, agent="orch", kind="read", path=path, turn=7, start=1, end=10) == ""
    assert read_dedupe.observe(tmp_path, agent="orch", kind="read", path=path, turn=8, start=1, end=10) == ""
    hint = read_dedupe.observe(tmp_path, agent="orch", kind="read", path=path, turn=9, start=4, end=12)
    assert "earlier turn 7" in hint
    assert read_dedupe.observe(tmp_path, agent="orch", kind="write", path=path, turn=10) == ""
    assert read_dedupe.observe(tmp_path, agent="orch", kind="read", path=path, turn=11, start=1, end=10) == ""

def test_guard_hint_names_the_earlier_turn(tmp_path) -> None:
    guard = _load("ce_guard_576", HOOKS / "guard.py")
    assert "_post_tool_activity" in guard.__dict__

    def run(turn: int, tool: str = "Read") -> str:
        event = {"hook_event_name": "PostToolUse", "tool_name": tool, "tool_input": {"file_path": "pkg/notes.py", "offset": 1, "limit": 10}, "cwd": str(tmp_path), "turn": turn, }
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            guard._post_tool_activity(event, "PostToolUse", (), "sess", False, False)
        return buffer.getvalue()

    assert "earlier turn" not in run(7)
    assert "earlier turn" not in run(8)
    hinted = run(9)
    assert "earlier turn 7" in hinted
    assert "additionalContext" in hinted
    run(10, "Edit")
    assert "earlier turn" not in run(11)

def test_third_read_protocol_stdout_is_one_object_with_the_overlap_hint(tmp_path, monkeypatch) -> None:
    for name in ("CHAOS_ENGINE_HOST", "GROK_HOOK_EVENT", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PLUGIN_ROOT", "CODEX_HOME", ):
        monkeypatch.delenv(name, raising=False)
    guard = _load("ce_guard_576_protocol", HOOKS / "guard.py")

    def run(turn: int, tool: str = "Read") -> dict:
        raw = json.dumps({"hook_event_name": "PostToolUse", "tool_name": tool, "tool_input": {"file_path": "pkg/notes.py", "offset": 1, "limit": 10}, "cwd": str(tmp_path), "turn": turn, "session_id": "read-hint", })
        stdout = io.StringIO()
        stderr = io.StringIO()
        previous_stdin = sys.stdin
        sys.stdin = io.StringIO(raw)
        try:
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = guard.main()
        finally:
            sys.stdin = previous_stdin
        rendered = stdout.getvalue().strip()
        value, end = json.JSONDecoder().raw_decode(rendered)
        assert not rendered[end:].strip()
        assert isinstance(value, dict)
        assert code == 0
        assert "Hook protocol error" not in stderr.getvalue()
        return value

    assert "earlier turn" not in json.dumps(run(7))
    assert "earlier turn" not in json.dumps(run(8))
    third = json.dumps(run(9))
    assert "earlier turn 7" in third
    assert "Repeat reminder" in third
    assert "earlier turn" not in json.dumps(run(10, "Bash"))

def test_pr_watch_blocks_with_backoff_and_no_network(monkeypatch, capsys) -> None:
    def explode(*_args, **_kwargs):
        raise AssertionError("network")

    monkeypatch.setattr(pr_watch, "_gh_fetch", explode)
    states = iter(("pending", "green"))
    slept: list[float] = []
    code = pr_watch.main(["12", "--until", "green", "--backoff", "1"], fetch=lambda _number: next(states), sleep=slept.append, )
    assert code == 0
    assert pr_watch.MIN_BACKOFF_SECONDS >= 60
    assert slept
    assert min(slept) >= 60
    assert "pr 12 green" in capsys.readouterr().out

def test_delegation_receipt_main_prints_the_run(tmp_path, capsys) -> None:
    record = tmp_path / "run.json"
    record.write_text(json.dumps({"wall_time": 1998, "requests": 113, "prompt_tokens": 174260, "generated_tokens": 12772, "generation_tok_s": [14, 15, 16], "max_context": 52000, "outcome": "budget-stop", }), encoding="utf-8", )
    assert delegation_receipt.main([str(record)]) == 0
    text = capsys.readouterr().out
    for label in ("wall time", "requests", "prompt tokens", "generated tokens", "median tok/s", "max context", "outcome", ):
        assert label in text
    assert "median tok/s: 15" in text
    assert "prompt tokens: 174260" in text
    assert "generated tokens: 12772" in text
    assert "max context: 52000" in text
    assert "outcome: budget-stop" in text

def test_orchestrator_state_round_trip(tmp_path) -> None:
    saved = orchestrator_state.save(tmp_path, pull_requests=[519, 576], shas=["a" * 40, "b" * 40], open_slices=["ws-c", "installer"], )
    assert orchestrator_state.load(tmp_path) == saved

def test_refresh_yields_and_timer_doctor_flags_a_missing_path(tmp_path, monkeypatch) -> None:
    argv = stores.refresh_priority_argv(["python3", "tool.py", "stores", "refresh"])
    assert "19" in argv
    assert "ionice" in argv
    assert "3" in argv
    assert "0,1" in argv
    unit = stores.systemd_unit([sys.executable, str(stores.__file__), "stores", "refresh"])
    assert "Nice=19" in unit
    assert "CPUQuota=200%" in unit
    assert "IOSchedulingClass=idle" in unit
    assert stores.timer_path_doctor(unit) == ""
    broken = stores.systemd_unit(["/usr/bin/python3", "/no/such/chaos-engine-tool.py", "stores", "refresh"])
    failure = stores.timer_path_doctor(broken)
    assert failure
    assert "chaos-engine-tool.py" in failure

    slots = tmp_path / "slots.json"
    slots.write_text(json.dumps({"slots": [{"is_processing": True}]}), encoding="utf-8")
    monkeypatch.setenv("CHAOS_ENGINE_MODEL_SLOTS", str(slots))
    called: list[object] = []
    assert stores.maybe_spawn_refresh(tmp_path, popen=lambda *args, **kwargs: called.append(args)) == "deferred"
    assert stores.refresh(tmp_path, runner=lambda *args, **kwargs: called.append(args)) == 0
    assert called == []
    assert stores.local_model_generating({"slots": [{"is_processing": False}]}) is False

def test_spawn_prefix_is_on_the_refresh_command(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("CHAOS_ENGINE_STORE_REFRESH", "1")
    monkeypatch.delenv("CHAOS_ENGINE_MODEL_SLOTS", raising=False)
    monkeypatch.setattr(stores, "_spawn_stores_current", lambda _cwd: False)
    monkeypatch.setattr(stores, "default_branch_commit", lambda _cwd: "abc")
    monkeypatch.setattr(stores, "resolve_common_dir", lambda _cwd: tmp_path)
    monkeypatch.setattr(stores, "resolve_primary_root", lambda cwd: cwd)
    monkeypatch.setattr(stores, "_refresh_already_running", lambda _common: False)
    seen: list[list[str]] = []

    def popen(command, **_kwargs):
        seen.append(list(command))
        return object()

    assert stores.maybe_spawn_refresh(tmp_path, popen=popen) == "spawned"
    assert seen
    assert "19" in seen[0]
    assert "ionice" in seen[0]
    assert "--if-stale" in seen[0]

def test_delegate_context_caps_at_budget_and_warns_on_oversized_n_ctx() -> None:
    context_budget = _load("ce_context_budget_576", RUNTIME / "context_budget.py")
    assert context_budget.delegate_context_limit(131072, 60000) == 60000
    warning = context_budget.n_ctx_doctor(131072, 60000)
    assert warning
    assert "131072" in warning
    assert "60000" in warning
    assert context_budget.delegate_context_limit(60000, 60000) == 60000
    assert context_budget.n_ctx_doctor(60000, 60000) == ""
