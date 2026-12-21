"""Default-on sticky checklist: session plan, tool names, live projection, pane."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root, runtime_root  # noqa: E402

sys.path.insert(0, str(runtime_root(ROOT)))

import install_options  # noqa: E402
import plan_model  # noqa: E402
import plan_pane  # noqa: E402

KERNEL = hooks_root(ROOT) / "kernel.py"
MATCHERS = hooks_root(ROOT) / "matchers.json"

def _kernel():
    specification = importlib.util.spec_from_file_location("chaos_engine_kernel_sticky", KERNEL)
    if specification is None or specification.loader is None:
        raise RuntimeError("kernel module is unavailable")
    module = importlib.util.module_from_spec(specification)
    sys.modules[specification.name] = module
    specification.loader.exec_module(module)
    return module

def _todos(title: str = "Ship") -> dict:
    return {"todos": [{"id": "s1", "content": title, "status": "pending"}, {"id": "s2", "content": "Next", "status": "pending"}]}

def test_catalog_checklist_defaults_on_with_opt_out():
    checklist = install_options.BY_KEY["plan.sticky_checklist"]
    pane = install_options.BY_KEY["plan.auto_pane"]
    comment = install_options.BY_KEY["plan.sticky_comment"]
    assert checklist.default is True
    assert pane.default is True
    assert comment.default is False
    assert checklist.env == ("CHAOS_ENGINE_STICKY_CHECKLIST",)
    assert pane.env == ("CHAOS_ENGINE_PLAN_AUTO_PANE",)

def test_matchers_include_extra_todo_tools():
    observational = json.loads(MATCHERS.read_text(encoding="utf-8"))["observational"]
    for name in ("manage_todo_list", "update_todos", "plan", "session/update", "TodoWrite"):
        assert name in observational

def test_auto_materialize_writes_checklist(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "tasks"))
    monkeypatch.chdir(tmp_path)
    kernel = _kernel()
    calls = (("TodoWrite", _todos("Claude")), ("update_plan", {"plan": [{"id": "s1", "step": "Codex", "status": "pending"}]}), ("todowrite", _todos("Open")), ("write_todos", _todos("Gemini")), ("manage_todo_list", _todos("Generic")), )
    for index, (tool, payload) in enumerate(calls):
        tasks = tmp_path / f"tasks-{index}"
        monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tasks))
        project = tmp_path / f"proj-{index}"
        project.mkdir()
        monkeypatch.chdir(project)
        assert kernel.mirror_todo_tool(tool, payload, session_id=f"sess-{index}-long") is True
        plans = list(tasks.glob("*.plan.json"))
        assert len(plans) == 1
        assert plans[0].name.startswith("session-")
        state = project / ".chaos-engine-state"
        assert (state / "active-checklist.md").is_file()
        checklist = (state / "active-checklist.txt").read_text(encoding="utf-8").strip()
        assert checklist.startswith("[Plan:")
        assert len(checklist) <= 160
        assert "[COMPLETE]" not in checklist

def test_opt_out_skips_projection(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "tasks"))
    monkeypatch.setenv("CHAOS_ENGINE_STICKY_CHECKLIST", "0")
    monkeypatch.chdir(tmp_path)
    plan = plan_model.fresh_plan("session-opt", [plan_model.blank_step("s1", "Hold", "pending")], goal="Active session checklist", )
    plan_model.save(plan)
    assert not (tmp_path / ".chaos-engine-state" / "active-checklist.md").exists()

def test_complete_projection_marks_header(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CHAOS_ENGINE_STICKY_CHECKLIST", raising=False)
    plan = plan_model.fresh_plan("session-done", [plan_model.blank_step("s1", "Hold", "done")], goal="Finished", )
    plan_model.write_active_checklist_projection(plan, root=tmp_path)
    text = (tmp_path / ".chaos-engine-state" / "active-checklist.txt").read_text(encoding="utf-8")
    assert "[COMPLETE]" in text
    assert len(text.strip()) <= 160

def test_pane_tmux_once_then_already_running(tmp_path, monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("CHAOS_ENGINE_TEST_REPO_GUARD", raising=False)
    monkeypatch.delenv("CHAOS_ENGINE_PLAN_AUTO_PANE", raising=False)
    monkeypatch.delenv("CHAOS_ENGINE_STICKY_CHECKLIST", raising=False)
    env = {"TMUX": "1", "TMUX_PANE": "%1", "TERM": "xterm"}
    with mock.patch("plan_pane.shutil.which", return_value="/usr/bin/tmux"), mock.patch("plan_pane.subprocess.run") as run:
        assert plan_pane.maybe_launch_watch_pane(tmp_path, env=env) == "launched"
        run.assert_called_once()
        argv = run.call_args.args[0]
        assert argv[:5] == ["tmux", "split-window", "-v", "-l", "10"]
        assert sys.executable in argv[-1]
        assert plan_pane.maybe_launch_watch_pane(tmp_path, env=env) == "already-running"
        run.assert_called_once()
    sentinel = json.loads((tmp_path / ".chaos-engine-state" / "plan-pane.json").read_text(encoding="utf-8"))
    assert sentinel["key"] == "tmux:%1"

def test_pane_zellij_and_windows(tmp_path, monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("CHAOS_ENGINE_TEST_REPO_GUARD", raising=False)
    env = {"ZELLIJ": "1", "ZELLIJ_SESSION_NAME": "main", "TERM": "xterm"}
    with mock.patch("plan_pane.shutil.which", return_value="/usr/bin/zellij"), mock.patch("plan_pane.subprocess.run") as run:
        assert plan_pane.maybe_launch_watch_pane(tmp_path, env=env) == "launched"
        assert run.call_args.args[0][:4] == ["zellij", "action", "new-pane", "--direction"]
    windows = tmp_path / "win"
    windows.mkdir()
    env = {"WT_SESSION": "9", "TERM": "xterm"}
    with mock.patch("plan_pane.os.name", "nt"), mock.patch("plan_pane.shutil.which", return_value="wt"), mock.patch("plan_pane.subprocess.Popen") as popen:
        assert plan_pane.maybe_launch_watch_pane(windows, env=env) == "launched"
        argv = popen.call_args.args[0]
        assert argv[:3] == ["wt", "-w", "0"]
        assert sys.executable in argv

def test_pane_noop_without_multiplexer_or_when_disabled(tmp_path, monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("CHAOS_ENGINE_TEST_REPO_GUARD", raising=False)
    assert plan_pane.maybe_launch_watch_pane(tmp_path, env={"TERM": "xterm"}) == "no-multiplexer"
    assert plan_pane.maybe_launch_watch_pane(tmp_path, env={"CI": "true", "TMUX": "1"}) == "disabled"
    assert plan_pane.maybe_launch_watch_pane(tmp_path, env={"TERM": "dumb", "TMUX": "1"}) == "disabled"
    assert (plan_pane.maybe_launch_watch_pane(tmp_path, env={"CHAOS_ENGINE_PLAN_AUTO_PANE": "0", "TMUX": "1"}) == "disabled")
