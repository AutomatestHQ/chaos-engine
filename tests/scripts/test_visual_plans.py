"""Sticky plan materialize, watch --latest, compact line, and todo mirror."""

from __future__ import annotations

import importlib.util
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root, runtime_root  # noqa: E402

sys.path.insert(0, str(runtime_root(ROOT)))

import plan_cli  # noqa: E402
import plan_model  # noqa: E402
import plan_render  # noqa: E402
import task_ledger  # noqa: E402

KERNEL = hooks_root(ROOT) / "kernel.py"

def _kernel():
    specification = importlib.util.spec_from_file_location("chaos_engine_kernel_plans", KERNEL)
    if specification is None or specification.loader is None:
        raise RuntimeError("kernel module is unavailable")
    module = importlib.util.module_from_spec(specification)
    sys.modules[specification.name] = module
    specification.loader.exec_module(module)
    return module

def test_scoped_and_big_materialize_trivial_one_file_does_not(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    assert plan_cli.materialize_after_scope("tiny", ["edit the file"], triage="trivial", files=["only.py"], ) == 0
    assert plan_cli.materialize_after_scope("also", ["one", "two"], triage="one-file", files=["only.py"], ) == 0
    assert list(tmp_path.glob("*.plan.json")) == []
    assert plan_cli.materialize_after_scope("wide", ["Slice the brief", "Wire the watcher"], triage="scoped", files=["a.py", "b.py"], goal="Sticky checklist", ) == 0
    wide = plan_model.load("wide")
    assert wide is not None
    assert wide["schema"] == "ce-plan/v1"
    assert [step["title"] for step in wide["steps"]] == ["Slice the brief", "Wire the watcher"]
    assert plan_cli.materialize_after_scope("huge", ["Rephrase", "Respec", "Replan"], triage="Big/Vague/Contract", files=["a.py", "b.py", "c.py"], ) == 0
    huge = plan_model.load("huge")
    assert huge is not None
    assert huge["schema"] == "ce-plan/v1"
    assert len(huge["steps"]) == 3

def test_watch_latest_waits_then_attaches(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    markdown = tmp_path / "in.md"
    markdown.write_text("- [ ] One\n", encoding="utf-8")

    def on_wait() -> None:
        if not plan_model.plan_path("job").is_file():
            assert plan_cli.main(["new", "job", "--from-md", str(markdown)]) == 0

    code = plan_cli.watch_task("", latest=True, is_tty=False, poll_s=1.0, sleep=lambda _delay: None, on_wait=on_wait, max_loops=1, )
    captured = capsys.readouterr()
    assert code != 6
    assert code == 0
    assert "Waiting for active ChaosEngine plan..." in captured.out
    assert "plan: no plan" not in captured.err
    assert "0/1 done" in captured.out

def test_watch_latest_switches_to_newer_open_plan(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    one = tmp_path / "one.md"
    two = tmp_path / "two.md"
    one.write_text("- [ ] Old\n", encoding="utf-8")
    two.write_text("- [ ] A\n- [ ] B\n", encoding="utf-8")
    assert plan_cli.main(["new", "old", "--from-md", str(one)]) == 0
    os.utime(plan_model.plan_path("old"), (1, 1))
    created = {"done": False}

    def on_wait() -> None:
        if created["done"]:
            return
        assert plan_cli.main(["new", "newer", "--from-md", str(two)]) == 0
        os.utime(plan_model.plan_path("newer"), (10, 10))
        created["done"] = True

    code = plan_cli.watch_task("", latest=True, is_tty=False, poll_s=1.0, sleep=lambda _delay: None, on_wait=on_wait, max_loops=2, )
    assert code != 6
    output = capsys.readouterr().out
    assert "0/1 done" in output
    assert "0/2 done" in output
    assert plan_cli.latest_active_task() == "newer"

def test_watch_latest_flag_needs_no_task(monkeypatch):
    seen: dict = {}

    def fake(task, **kwargs):
        seen["task"] = task
        seen["latest"] = kwargs.get("latest")
        seen["poll_s"] = kwargs.get("poll_s")
        return 0

    monkeypatch.setattr(plan_cli, "watch_task", fake)
    assert plan_cli.main(["watch", "--latest"]) == 0
    assert seen["latest"] is True
    assert seen["poll_s"] == 1.0
    assert plan_cli.main(["watch"]) == 2

def test_compact_line_is_at_most_160_characters():
    sample = {
        "steps": [
            {"id": "W1.1", "title": "Add", "status": "done"},
            {"id": "W1.2", "title": "Update", "status": "done"},
            {"id": "W1.3", "title": "Fix", "status": "done"},
            {"id": "W1.4", "title": "Wire pre-dispatch brief validator", "status": "in_progress"},
            {"id": "W2.1", "title": "Index", "status": "pending"},
            {"id": "W2.2", "title": "Add line", "status": "pending"},
        ]
    }
    line = plan_render.render_compact(sample)
    assert line == ("Plan [3/6]: ✓ W1.1–W1.3 | ◉ Now: W1.4 (Wire pre-dispatch brief validator) | · Next: W2.1")
    assert len(line) <= 160
    short = plan_render.render_compact({"steps": [{"id": "W1", "title": "A", "status": "done"}, {"id": "W2", "title": "B", "status": "in_progress"}, {"id": "W3", "title": "C", "status": "pending"}, ]})
    assert "1/3" in short
    assert len(short) <= 160
    long = plan_render.render_compact({"steps": [{"id": "W1", "title": "A" * 80, "status": "done"}, {"id": "W2", "title": "B" * 400, "status": "in_progress"}, {"id": "W3", "title": "C", "status": "pending"}, ]})
    assert len(long) <= 160
    assert "\n" not in long

def test_show_format_compact(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    plan = plan_model.fresh_plan("job", [plan_model.blank_step("W1", "A", "done"), plan_model.blank_step("W2", "B", "in_progress"), plan_model.blank_step("W3", "C", "pending"), ], now=0, )
    plan_model.save(plan)
    assert plan_cli.main(["show", "job", "--format", "compact"]) == 0
    line = capsys.readouterr().out.strip("\n")
    assert "1/3" in line
    assert len(line) <= 160

def test_fold_native_todo_aliases_and_host_status():
    assert plan_model.host_status("in_progress", "opencode") == "in_progress"
    assert plan_model.host_status("done", "gemini") == "completed"
    assert plan_model.host_status("in_progress", "codex") == "inProgress"
    todos = {"todos": [{"id": "s1", "content": "Ship", "status": "completed"}]}
    for name in ("todowrite", "write_todos"):
        folded = plan_model.fold_tool_call(name, todos, [])
        assert folded is not None
        assert folded[0]["status"] == "done"
        assert folded[0]["title"] == "Ship"
    created = plan_model.fold_tool_call("TaskCreate", {"subject": "Next", "activeForm": "Doing"}, [])
    assert created is not None
    assert created[0]["title"] == "Next"
    assert created[0]["status"] == "pending"
    updated = plan_model.fold_tool_call("TaskUpdate", {"taskId": created[0]["id"], "status": "in_progress", "activeForm": "Running"}, created, )
    assert updated is not None
    assert updated[0]["status"] == "in_progress"
    assert updated[0]["activeText"] == "Running"

def test_mirror_ignores_non_todo_and_applies_native_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    kernel = _kernel()
    started = time.perf_counter()
    for _ in range(30):
        assert kernel.mirror_todo_tool("Read", {"file_path": "a.py"}) is False
        assert kernel.mirror_todo_tool("Bash", {"command": "true"}) is False
    assert (time.perf_counter() - started) / 30 < 0.001
    assert list(tmp_path.glob("*.plan.json")) == []
    markdown = tmp_path / "in.md"
    markdown.write_text("- [ ] Keep\n", encoding="utf-8")
    assert plan_cli.main(["new", "job", "--from-md", str(markdown)]) == 0
    assert kernel.mirror_todo_tool("TaskCreate", {"taskId": "s2", "subject": "Follow"}, task="job", ) is True
    assert kernel.mirror_todo_tool("TaskUpdate", {"taskId": "s2", "status": "in_progress", "activeForm": "Following"}, task="job", ) is True
    assert kernel.mirror_todo_tool("todowrite", {"todos": [{"id": "s1", "content": "Keep", "status": "completed"}, {"id": "s2", "content": "Follow", "status": "in_progress"}]}, task="job", ) is True
    assert kernel.mirror_todo_tool("update_plan", {"plan": [{"id": "s1", "step": "Keep", "status": "completed"}, {"id": "s2", "step": "Follow", "status": "pending"}]}, task="job", ) is True
    loaded = plan_model.load("job")
    assert [step["status"] for step in loaded["steps"]] == ["done", "pending"]
    kinds = [row.get("kind") for row in task_ledger.entries("job")]
    assert "plan-step" in kinds
    before = plan_model.plan_path("job").read_bytes()
    assert kernel.mirror_todo_tool("Grep", {"pattern": "x"}) is False
    assert plan_model.plan_path("job").read_bytes() == before

def test_post_tool_use_mirrors_only_todo_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    kernel = _kernel()
    markdown = tmp_path / "in.md"
    markdown.write_text("- [ ] Keep\n", encoding="utf-8")
    assert plan_cli.main(["new", "job", "--from-md", str(markdown)]) == 0
    before = plan_model.plan_path("job").read_bytes()
    read_event = kernel.normalize_event({"hook_event_name": "PostToolUse", "session_id": "plan-session", "tool_name": "Read", "tool_input": {"file_path": "a.py"}, }, "claude", )
    assert kernel.evaluate(read_event).decision == "allow"
    assert plan_model.plan_path("job").read_bytes() == before
    todo_event = kernel.normalize_event({"hook_event_name": "PostToolUse", "session_id": "plan-session", "tool_name": "write_todos", "tool_input": {"todos": [{"id": "s1", "content": "Keep", "status": "in_progress"}]}, }, "claude", )
    assert kernel.evaluate(todo_event).decision == "allow"
    assert plan_model.load("job")["steps"][0]["status"] == "in_progress"
