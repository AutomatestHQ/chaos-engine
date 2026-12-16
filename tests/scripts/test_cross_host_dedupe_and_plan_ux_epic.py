"""Epic #650 verification matrix: cross-host dedupe, 8-host schemas, plan reset & TUI UX."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))

from runtime import (  # noqa: E402
    hook_surfaces,
    hosts,
    plan_autoseed,
    plan_cli,
    plan_model,
    plan_pane,
    plan_render,
    setup_optimizer,
    user_layer,
)
from runtime.repo_layout import hooks_root, installer_entry, tool_entry  # noqa: E402


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _iso_tasks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "tasks"))
    monkeypatch.setenv("CHAOS_ENGINE_STICKY_CHECKLIST", "1")
    monkeypatch.chdir(tmp_path)


def _fake_source(root: Path) -> None:
    payload = (
        "hooks/launch.py",
        "hooks/launch.js",
        "runtime/user_layer.py",
        "companions/style-card.md",
        "skills/chaos-engine/SKILL.md",
        "skills/brain-retrieval/SKILL.md",
        "identity.md",
        "references/lifecycle-hooks.md",
        "tool.py",
        "install.py",
    )
    for rel in payload:
        path = root / "harness" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rel + "\n", encoding="utf-8")


# 1. Cross-tool inheritance suppression (project & user layers, launch.py & launch.js)
def test_suite1_cross_tool_inheritance_suppression(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    launch_py = hooks_root(ROOT) / "launch.py"
    launch_js = hooks_root(ROOT) / "launch.js"
    launch_mod = _load(launch_py, "ce_epic650_launch")

    # Python host detection & guard across project + user layers
    for layer in ("project", "user"):
        for foreign_env in ({"GROK_HOOK_EVENT": "PreToolUse"}, {"COPILOT_CLI": "1"}):
            for adapter in ("claude", "cursor"):
                env = {"CHAOS_ENGINE_LAYER": layer, "ANTIGRAVITY_AGENT": "1", **foreign_env}
                assert launch_mod._foreign_host_guard(adapter, env=env, payload="{}") is True

                completed = subprocess.run([sys.executable, str(launch_py), adapter, "PreToolUse"], input="{}", env={**os.environ, **env}, capture_output=True, text=True, check=False, cwd=tmp_path, )
                assert completed.returncode == 0
                assert completed.stdout == ""

    # Native host still runs (guard returns False) even with ANTIGRAVITY_AGENT present
    assert (launch_mod._foreign_host_guard("grok", env={"CHAOS_ENGINE_LAYER": "project", "GROK_HOOK_EVENT": "PreToolUse", "ANTIGRAVITY_AGENT": "1"}, payload="{}", ) is False)
    assert (launch_mod._foreign_host_guard("claude", env={"CHAOS_ENGINE_LAYER": "user", "CLAUDE_CODE_ENTRYPOINT": "cli", "ANTIGRAVITY_AGENT": "1"}, payload="{}", ) is False)

    node = shutil.which("node")
    if node:
        for layer in ("project", "user"):
            for foreign_env in ({"GROK_HOOK_EVENT": "PreToolUse"}, {"COPILOT_CLI": "1"}):
                completed = subprocess.run([node, str(launch_js), "claude", "PreToolUse"], input="{}", env={**os.environ, "CHAOS_ENGINE_LAYER": layer, **foreign_env}, capture_output=True, text=True, check=False, cwd=tmp_path, )
                assert completed.returncode == 0
                assert completed.stdout == ""


# 2. Legacy hooks, companion JS hooks, duplicate skills & stale hashed cache cleanup
def test_suite2_legacy_hooks_companion_plugins_and_stale_cache_cleanup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "proj"
    home = tmp_path / "home"
    src = tmp_path / "src"
    data = tmp_path / "data"
    project.mkdir()
    _fake_source(src)

    # Legacy global standalone hooks (regular files) + a symlink that must be kept
    legacy_files = (home / ".grok" / "hooks" / "chaos-engine.json", home / ".copilot" / "hooks" / "chaos-engine.json", home / ".config" / "opencode" / "plugins" / "chaos-engine-user.js", )
    for path in legacy_files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}\n", encoding="utf-8")
    sym_target = tmp_path / "keep.json"
    sym_target.write_text("{}\n", encoding="utf-8")
    sym = home / ".grok" / "hooks" / "custom-symlink.json"
    sym.symlink_to(sym_target)

    # Stale hashed marketplace & plugin caches + valid project/non-CE entries
    stale_hash = "chaos-engine-0123456789ab"
    for base in (home / ".claude" / "plugins" / "marketplaces", home / ".claude" / "plugins" / "cache"):
        (base / stale_hash).mkdir(parents=True, exist_ok=True)
        (base / stale_hash / "x.txt").write_text("stale", encoding="utf-8")
        (base / "chaos-engine-project").mkdir(parents=True, exist_ok=True)
        (base / "other-plugin").mkdir(parents=True, exist_ok=True)

    known_mp = home / ".claude" / "plugins" / "known_marketplaces.json"
    known_mp.write_text(json.dumps({stale_hash: {}, "chaos-engine-project": {}}), encoding="utf-8")
    installed_pl = home / ".claude" / "plugins" / "installed_plugins.json"
    installed_pl.write_text(json.dumps({"plugins": {f"chaos-engine@{stale_hash}": [], "chaos-engine@chaos-engine-project": []}}), encoding="utf-8", )

    dry = setup_optimizer.heal_upgrade_debris(project, home=home, dry_run=True)
    assert all(path.exists() for path in legacy_files)
    assert dry["fixed"]

    setup_optimizer.heal_upgrade_debris(project, home=home, dry_run=False)
    for path in legacy_files:
        assert not path.exists()
    assert sym.is_symlink()
    assert not (home / ".claude" / "plugins" / "marketplaces" / stale_hash).exists()
    assert not (home / ".claude" / "plugins" / "cache" / stale_hash).exists()
    assert (home / ".claude" / "plugins" / "marketplaces" / "chaos-engine-project").is_dir()
    assert (home / ".claude" / "plugins" / "cache" / "other-plugin").is_dir()
    assert stale_hash not in json.loads(known_mp.read_text(encoding="utf-8"))
    assert f"chaos-engine@{stale_hash}" not in json.loads(installed_pl.read_text(encoding="utf-8"))["plugins"]

    # Also verify companion plugin payloads emit zero JS/command hooks & no duplicate skills
    for name in ("caveman", "ponytail"):
        payload = hosts.companion_plugin_payload(name)
        manifest = json.loads(payload[f"plugins/{name}/.claude-plugin/plugin.json"].decode("utf-8"))
        assert manifest.get("hooks", {}) == {}
    mp_docs = hosts.marketplace_documents("chaos-engine-test", "1.0.0")
    ce_entry = mp_docs[".claude-plugin/marketplace.json"]["plugins"][0]
    skills = ce_entry.get("skills")
    if isinstance(skills, list):
        assert len(skills) == len(set(skills))
    else:
        assert skills is None

    monkeypatch.setenv("CHAOS_ENGINE_USER_HOME", str(home))
    monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(data))
    for env_key in ("CODEX_HOME", "COPILOT_HOME", "GROK_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(env_key, raising=False)
    (home / ".grok" / "hooks" / "chaos-engine.json").write_text("{}\n", encoding="utf-8")
    user_layer.install_user_layer(home=home, project=project, source=src, commit="abc", hosts=("grok",))
    assert not (home / ".grok" / "hooks" / "chaos-engine.json").exists()


# 3. Official 8-host event schema conformance across project + user configs
def test_suite3_official_eight_host_schema_conformance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    kernel = _load(hooks_root(ROOT) / "kernel.py", "ce_epic650_kernel")

    # Grok emits single-channel systemMessage (never paired with additionalContext when systemMessage present)
    for ev in ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"):
        adapted = kernel.adapt_hook_output({"additionalContext": "ok", "systemMessage": "msg"}, ev, "grok")
        assert "systemMessage" in adapted
        assert "additionalContext" not in adapted

    # User-layer native schemas for Copilot, Cursor, Gemini, Antigravity, Codex, OpenCode
    src = tmp_path / "src"
    home = tmp_path / "home"
    data = tmp_path / "data"
    _fake_source(src)
    monkeypatch.setenv("CHAOS_ENGINE_USER_HOME", str(home))
    monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(data))
    for env_key in ("CODEX_HOME", "COPILOT_HOME", "GROK_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(env_key, raising=False)
    user_layer.install_user_layer(home=home, project=tmp_path / "proj", source=src, commit="abc", hosts=("copilot", "cursor", "gemini", "antigravity", "codex", "opencode"), )

    copilot = json.loads((home / ".copilot" / "hooks" / "chaos-engine-user.json").read_text(encoding="utf-8"))
    assert copilot["version"] == 1
    assert {"sessionStart", "sessionEnd", "userPromptSubmitted", "preToolUse", "postToolUse", "subagentStart", "subagentStop", "agentStop", "errorOccurred", } <= set(copilot["hooks"])
    assert "bash" in copilot["hooks"]["preToolUse"][0] and "powershell" in copilot["hooks"]["preToolUse"][0]

    cursor_user = json.loads((home / ".cursor" / "hooks.json").read_text(encoding="utf-8"))
    assert cursor_user["version"] == 1
    assert "sessionEnd" in cursor_user["hooks"]
    assert cursor_user["hooks"]["preToolUse"][0].get("failClosed") is False

    cursor_project = hook_surfaces.cursor_hooks_document()
    assert cursor_project["version"] == 1
    for ev in ("preToolUse", "beforeShellExecution", "beforeReadFile"):
        assert cursor_project["hooks"][ev][0].get("failClosed") is True

    gemini = json.loads((home / ".gemini" / "settings.json").read_text(encoding="utf-8"))
    assert {"SessionStart", "SessionEnd", "BeforeAgent", "AfterAgent", "BeforeTool", "AfterTool"} <= set(gemini["hooks"])

    ag_doc = hook_surfaces.antigravity_hooks_document()
    assert len(hook_surfaces.antigravity_hook_events(ag_doc)) == 6
    assert (home / ".config" / "opencode" / "plugins" / "chaos-engine-user" / "index.js").is_file()
    assert hook_surfaces.opencode_plugin_source() != ""
    assert (home / ".codex" / "hooks.json").is_file()


# 4. Plan clear-before-fill & ledger epoch isolation
def test_suite4_plan_clear_before_fill_and_epoch_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _iso_tasks(tmp_path, monkeypatch)
    old_steps = [plan_model.blank_step(f"s{i}", f"Old auth task {i}", "done" if i <= 3 else "pending") for i in range(1, 6)]
    old = plan_model.fresh_plan("session", old_steps, now=10.0)
    plan_model.save(old)
    plan_model.seed_ledger(old, now=10.0)
    assert plan_model.progress(plan_model.load("session")) == (3, 5)

    # Fresh 4-step TodoWrite resets cleanly to 0/4 (never 3/9)
    assert plan_model.apply_fold(
        "session",
        "TodoWrite",
        {
            "todos": [
                {"content": "Design billing schema", "status": "pending"},
                {"content": "Build invoice endpoint", "status": "pending"},
                {"content": "Add unit tests", "status": "pending"},
                {"content": "Open pull request", "status": "pending"},
            ]
        },
    )
    loaded = plan_model.load("session")
    assert len(loaded["steps"]) == 4
    assert plan_model.progress(loaded) == (0, 4)

    # CLI clear & --replace
    md = tmp_path / "p.md"
    md.write_text("- [ ] Alpha\n- [ ] Beta\n", encoding="utf-8")
    assert plan_cli.main(["new", "explicit-a", "--from-md", str(md)]) == 0
    assert plan_cli.main(["new", "explicit-a", "--from-md", str(md), "--replace"]) == 0
    assert plan_cli.main(["clear", "explicit-a"]) == 0
    assert plan_model.load("explicit-a") is None

    # SessionStart clears stale session plan, while SubagentStart preserves active plan
    guard = _load(hooks_root(ROOT) / "guard.py", "ce_epic650_guard")
    plan_model.save(plan_model.fresh_plan("session", [plan_model.blank_step("s1", "Active task", "in_progress")], now=20.0))
    guard._sync_plan_subagent_start({"hook_event_name": "SubagentStart", "agent_id": "sub1", "description": "Active"}, tmp_path)
    assert plan_model.load("session") is not None
    guard._clear_stale_session_plan(tmp_path, "fresh-top-session")
    assert plan_model.load("session") is None


# 5. Plan TUI visual & width assertions
def test_suite5_plan_tui_visual_width_and_geometry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class _Tty(io.StringIO):
        encoding = "utf-8"

        def isatty(self) -> bool:
            return True

    monkeypatch.setenv("COLORTERM", "truecolor")
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(plan_render.ce_ui.shutil, "get_terminal_size", lambda fallback=(80, 24): os.terminal_size((68, 24)))

    plan = {
        "task": "demo-650",
        "steps": [
            {"id": "s1", "title": "First completed item", "status": "done"},
            {"id": "s2", "title": "Second active step with a deliberately long title for ellipsis truncation verification", "status": "in_progress", "activeText": "Running parity matrix", },
        ],
    }
    caps_ansi = plan_render.caps_for(_Tty())
    out_ansi = plan_render.render_tui(plan, caps_ansi, elapsed_seconds=65)
    assert "\x1b[" in out_ansi
    stripped = [re.sub(r"\x1b\[[0-9;]*m", "", ln) for ln in out_ansi.splitlines()]
    assert all(len(ln) <= 68 for ln in stripped)
    assert "50%" in "\n".join(stripped)
    assert "↳ Running parity matrix (01:05)" in "\n".join(stripped)
    assert "Second active step with a deliberately long title" in "\n".join(stripped)
    assert "truncation verification" in "\n".join(stripped)
    assert "…" not in "\n".join(stripped)

    monkeypatch.setenv("NO_COLOR", "1")
    out_plain = plan_render.render_tui(plan, plan_render.caps_for(_Tty()), elapsed_seconds=65)
    assert "\x1b[" not in out_plain
    assert all(len(ln) <= 68 for ln in out_plain.splitlines())

    popped: list[list[str]] = []
    monkeypatch.setattr(plan_pane.subprocess, "Popen", lambda argv, **_k: popped.append(list(argv)))
    monkeypatch.setattr(plan_pane.shutil, "which", lambda name: "/usr/bin/gnome-terminal" if name == "gnome-terminal" else None)
    assert plan_pane.maybe_launch_watch_pane(tmp_path, env={"DISPLAY": ":1", "CHAOS_ENGINE_PLAN_PANE_MODE": "window"}) == "launched"
    assert any(arg.startswith("--geometry=96x") for arg in popped[0])
    assert "--hide-menubar" in popped[0]


# 6. End-to-end 0/9 -> 9/9 auto-advancement
def test_suite6_end_to_end_nine_step_auto_advancement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _iso_tasks(tmp_path, monkeypatch)
    monkeypatch.delenv("CHAOS_ENGINE_PLAN_TASK", raising=False)
    dg = _load(hooks_root(ROOT) / "delegation_gate.py", "ce_epic650_dg")
    guard = _load(hooks_root(ROOT) / "guard.py", "ce_epic650_guard")

    titles = ["Slice 1 host guard", "Slice 2 cache cleanup", "Slice 3 Grok schema", "Slice 4 TUI renderer", "Slice 5 reset contract", "Run pytest unit suite", "Git commit wave changes", "Git push branch to origin", "Open draft PR #654", ]
    steps = [plan_model.blank_step(f"s{i}", title, "pending") for i, title in enumerate(titles, start=1)]
    plan_model.save(plan_model.fresh_plan("epic-650", steps, goal="Ship #650", now=10.0))
    assert plan_model.progress(plan_model.load("epic-650")) == (0, 9)

    # Slices 1-5 via delegation PreToolUse -> SubagentStop
    for i in range(1, 6):
        dg._open_named(tmp_path, dg._step_id("worker", f"slice {i}"), "worker", f"Slice {i}")
        mid = plan_model.load("epic-650")
        assert mid["steps"][i - 1]["status"] == "in_progress"
        dg.note_subagent_stop(tmp_path, failed=False)

    # Steps 6-9 via PostToolUse bash milestones
    events = [
        ("pytest -q tests/scripts/test_hook_parity.py", "9 passed\n"),
        ("git commit -m 'Wave 5'", "[branch abc1234] Wave 5\n"),
        ("git push origin ChaosEngine/epic-650", "Everything up-to-date\n"),
        ("gh pr create --draft", "https://github.com/ShaftHQ/chaos-engine/pull/654\n"),
    ]
    for cmd, stdout in events:
        guard._sync_plan_post_tool({"cwd": str(tmp_path), "tool_name": "Bash", "tool_response": {"stdout": stdout}}, "Bash", {"command": cmd}, (cmd,), )

    final = plan_model.load("epic-650")
    assert plan_model.progress(final) == (9, 9)
    assert all(step["status"] == "done" for step in final["steps"])
    assert final["steps"][6]["evidence"][0]["kind"] == "commit"
    assert final["steps"][8]["evidence"][0]["ref"] == "#654"


def test_review1_regressions_named_plan_checklist_repo_local_and_subdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    guard = _load(hooks_root(ROOT) / "guard.py", "ce_epic650_guard")
    dg = _load(hooks_root(ROOT) / "delegation_gate.py", "ce_epic650_dg")

    repo = tmp_path / "repo"
    sub = repo / "src" / "pkg"
    sub.mkdir(parents=True)
    (repo / ".git").mkdir()
    local_tasks = repo / ".chaos-engine-state" / "tasks"
    local_tasks.mkdir(parents=True)

    # 1) Named repo-local plan active + absent session.plan.json -> SessionStart preserves active-checklist.md
    monkeypatch.chdir(repo)
    monkeypatch.setenv("CHAOS_ENGINE_STICKY_CHECKLIST", "1")
    monkeypatch.delenv("CHAOS_ENGINE_PLAN_TASK", raising=False)
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(local_tasks))
    named = plan_model.fresh_plan("named-local", [plan_model.blank_step("s1", "Repo local slice 1", "pending")], goal="Repo local goal", now=10.0, )
    plan_model.save(named)
    checklist_md = repo / ".chaos-engine-state" / "active-checklist.md"
    assert "Repo local goal" in checklist_md.read_text(encoding="utf-8")

    # Even with CHAOS_ENGINE_TASKS_DIR unset, fresh SessionStart isolates the session
    # by resetting active-checklist.md to empty and binding .active-session.json to "".
    monkeypatch.delenv("CHAOS_ENGINE_TASKS_DIR", raising=False)
    guard._clear_stale_session_plan(repo, "sess-named-1")
    assert "Waiting for task (0/0)" in checklist_md.read_text(encoding="utf-8")

    # Explicit resume rebinds the active session to named-local, after which
    # SubagentStart / Stop / PostToolUse operate on repo-local tasks even with CHAOS_ENGINE_TASKS_DIR unset.
    plan_model.bind_active_task("named-local", session_id="sess-named-1", root=repo)

    # 2) SubagentStart + Stop plan sync work on repo-local plans when CHAOS_ENGINE_TASKS_DIR is unset
    guard._sync_plan_subagent_start({"hook_event_name": "SubagentStart", "agent_id": "sub-local", "description": "Repo local slice 1"}, sub, )
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(local_tasks))
    assert plan_model.load("named-local")["steps"][0]["status"] == "in_progress"
    monkeypatch.delenv("CHAOS_ENGINE_TASKS_DIR", raising=False)

    capsys.readouterr()
    guard._emit_notes({"cwd": str(sub), "session_id": "sess-named-1"}, "Stop", "sess-named-1", False, "", {}, ())
    stop_out = capsys.readouterr().out
    assert "named-local" in stop_out

    # 3) Subdirectory cwd cleans root/.chaos-engine-state/delegation-plan-step.json on PostToolUse subagent
    dg._remember_step(repo, "s1", "named-local")
    assert dg._plan_step_path(repo).is_file()
    guard._sync_plan_post_tool({"cwd": str(sub), "tool_name": "Task", "tool_response": {"stdout": "done"}}, "Task", {"description": "Repo local slice 1"}, (), )
    assert not dg._plan_step_path(repo).exists()
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(local_tasks))
    assert plan_model.load("named-local")["steps"][0]["status"] == "done"


def test_review2_linked_worktree_overlay_fallback_resolves_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "wt-repo"
    (repo / ".git").mkdir(parents=True)
    # Copy real harness/runtime and harness/hooks, and materialize ONLY .chaos-engine/hooks/ (no .chaos-engine/runtime/)
    shutil.copytree(ROOT / "harness" / "runtime", repo / "harness" / "runtime")
    shutil.copytree(ROOT / "harness" / "hooks", repo / ".chaos-engine" / "hooks")

    wt_hooks = repo / ".chaos-engine" / "hooks"
    monkeypatch.syspath_prepend(str(wt_hooks))
    wt_guard = _load(wt_hooks / "guard.py", "ce_wt_review2_guard")
    wt_dg = _load(wt_hooks / "delegation_gate.py", "ce_wt_review2_dg")
    wt_kernel = _load(wt_hooks / "kernel.py", "ce_wt_review2_kernel")

    autoseed_mod = wt_guard._plan_autoseed_api()
    assert autoseed_mod is not None
    assert Path(autoseed_mod.__file__).resolve().parent == (repo / "harness" / "runtime").resolve()

    dg_autoseed = wt_dg._load_runtime("runtime/plan_autoseed.py")
    assert Path(dg_autoseed.__file__).resolve().parent == (repo / "harness" / "runtime").resolve()

    old_cli = sys.modules.pop("plan_cli", None)
    old_model = sys.modules.pop("plan_model", None)
    try:
        cli_mod, model_mod = wt_kernel._plan_modules()
        assert Path(cli_mod.__file__).resolve().parent == (repo / "harness" / "runtime").resolve()
        assert Path(model_mod.__file__).resolve().parent == (repo / "harness" / "runtime").resolve()
    finally:
        if old_cli is not None:
            sys.modules["plan_cli"] = old_cli
        if old_model is not None:
            sys.modules["plan_model"] = old_model


def test_review2_clear_stale_session_plan_never_stamps_marker_when_autoseed_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _iso_tasks(tmp_path, monkeypatch)
    plan_model.save(plan_model.fresh_plan("session", [plan_model.blank_step("s1", "Old", "done")], now=5.0))
    guard = _load(hooks_root(ROOT) / "guard.py", "ce_epic650_guard_nomarker")
    monkeypatch.setattr(guard, "_plan_autoseed_api", lambda: None)

    guard._clear_stale_session_plan(tmp_path, "sess-no-autoseed")
    marker = tmp_path / ".chaos-engine-state" / "sessions" / "sess-no-autoseed.plan-cleared"
    assert not marker.exists()
    assert plan_model.load("session") is not None


def test_review2_mirror_todo_tool_does_not_overwrite_completed_named_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _iso_tasks(tmp_path, monkeypatch)
    monkeypatch.delenv("CHAOS_ENGINE_PLAN_TASK", raising=False)
    kernel = _load(hooks_root(ROOT) / "kernel.py", "ce_epic650_kernel_mirror")

    done_plan = plan_model.fresh_plan("completed-feat", [plan_model.blank_step("s1", "Shipped feature A", "done")], goal="Done feat", now=10.0, )
    plan_model.save(done_plan)

    assert kernel.mirror_todo_tool("TodoWrite", {"todos": [{"content": "Brand new session task", "status": "in_progress"}]}, session_id="abc12345", )
    unchanged = plan_model.load("completed-feat")
    assert [s["title"] for s in unchanged["steps"]] == ["Shipped feature A"]

    sess = plan_model.load("session-abc12345")
    assert sess is not None
    assert [s["title"] for s in sess["steps"]] == ["Brand new session task"]


def test_review2_shell_mutations_trigger_begin_diff_and_direct_edits_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    guard = _load(hooks_root(ROOT) / "guard.py", "ce_epic650_guard_shell_diff")
    for idx, cmd in enumerate(("sed -i 's/old/new/' README.md", "python3 -c \"open('README.md','w').write('new')\"", ), start=1, ):
        repo = tmp_path / f"repo-{idx}"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.invalid"], check=True)
        (repo / "README.md").write_text("old\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
        monkeypatch.chdir(repo)

        guard._delegation_block({"cwd": str(repo)}, "PreToolUse", "Bash", {"command": cmd}, (cmd,))
        snap = repo / ".chaos-engine-state" / "diff-snapshot.json"
        assert snap.is_file(), f"missing diff-snapshot.json for {cmd}"

        (repo / "README.md").write_text("new\n", encoding="utf-8")
        guard._finish_delegation_diff({"cwd": str(repo)}, "Bash", {"command": cmd}, (cmd,))
        log_path = repo / ".chaos-engine-state" / "direct-edits.jsonl"
        assert log_path.is_file(), f"missing direct-edits.jsonl for {cmd}"
        assert "README.md" in log_path.read_text(encoding="utf-8")


# 7. Issue #658: Session-scoped plan isolation, Antigravity native todo mirroring, and empty-state TUI
def test_issue_658_fresh_session_hides_stale_named_plan_and_renders_empty_tui(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _iso_tasks(tmp_path, monkeypatch)
    (tmp_path / ".chaos-engine").mkdir()
    guard = _load(hooks_root(ROOT) / "guard.py", "ce_epic658_guard")

    stale_steps = [plan_model.blank_step(f"s{i}", f"Policy step {i}", "done" if i <= 5 else "pending") for i in range(1, 10)]
    plan_model.save(plan_model.fresh_plan("policy-645", stale_steps, goal="Old policy 645", now=10.0))
    assert plan_cli.latest_active_task(root=tmp_path) == "policy-645"

    # Fresh top-level SessionStart hides stale named plan and resets active-checklist.md
    guard._clear_stale_session_plan(tmp_path, "fresh-agy-session")
    assert plan_cli.latest_active_task(root=tmp_path) is None
    checklist_md = (tmp_path / ".chaos-engine-state" / "active-checklist.md").read_text(encoding="utf-8")
    assert "Waiting for task (0/0)" in checklist_md

    # watch_task(--latest) in TTY mode renders empty TUI box (never policy-645)
    class _Tty(io.StringIO):
        encoding = "utf-8"

        def isatty(self) -> bool:
            return True

    sink = _Tty()
    caps = plan_render.fixed_caps(unicode=True, width=72, tty=True, color="truecolor")
    rc = plan_cli.watch_task("", latest=True, is_tty=True, caps=caps, out=sink, max_loops=0, project=tmp_path)
    assert rc == 0
    rendered = sink.getvalue()
    assert "ChaosEngine Plan" in rendered
    assert "Ready" in rendered
    assert "0/0 done" in rendered
    assert "policy-645" not in rendered


def test_issue_658_subagent_and_antigravity_native_steps_bind_fresh_plan_without_hijack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _iso_tasks(tmp_path, monkeypatch)
    (tmp_path / ".chaos-engine").mkdir()
    guard = _load(hooks_root(ROOT) / "guard.py", "ce_epic658_guard2")
    kernel = _load(hooks_root(ROOT) / "kernel.py", "ce_epic658_kernel")

    stale = plan_model.fresh_plan("policy-645", [plan_model.blank_step("s1", "Old policy step", "pending")], goal="Old policy 645", now=10.0, )
    plan_model.save(stale)

    # Fresh SessionStart
    guard._clear_stale_session_plan(tmp_path, "agy-sess-77")
    assert plan_cli.latest_active_task(root=tmp_path) is None

    # 1) Subagent in fresh session creates a new session plan, leaving policy-645 untouched
    assert plan_autoseed.resolve_active_plan(tmp_path) == "session-agy-sess-77"
    plan_autoseed.record_delegation_start("session-agy-sess-77", "dlg-1", "host-writer/paid-brief.md")
    assert plan_model.load("policy-645")["steps"][0]["status"] == "pending"
    assert len(plan_model.load("policy-645")["steps"]) == 1
    assert plan_cli.latest_active_task(root=tmp_path) == "session-agy-sess-77"

    # 2) Clear session and replay Antigravity native 7-step list via PostToolUse
    guard._clear_stale_session_plan(tmp_path, "agy-sess-88")
    assert plan_cli.latest_active_task(root=tmp_path) is None
    steps_payload = {"steps": [{"title": f"Wave {i}: native step {i}", "status": "in_progress" if i == 1 else "pending"} for i in range(1, 8)]}
    assert kernel.mirror_todo_tool("set_plan", steps_payload, session_id="agy-sess-88") is True
    bound = plan_cli.latest_active_task(root=tmp_path)
    assert bound == "session-agy-sess-88"
    loaded = plan_model.load(bound)
    assert len(loaded["steps"]) == 7
    assert loaded["steps"][0]["status"] == "in_progress"

    # 3) Explicit tool.py resume rebinds to policy-645
    from runtime import task_ledger

    task_ledger.record("policy-645", "s1", next_action="Resume policy 645", now=50.0, )
    assert task_ledger.main(["policy-645"], command="resume") == 0
    assert plan_cli.latest_active_task(root=tmp_path) == "policy-645"

    # 4) SubagentStart & PreCompact/PostCompact preserve bound plan
    guard._session_start_output({"hook_event_name": "SessionStart", "native_hook_event_name": "SubagentStart", "agent_id": "sub-1", "session_id": "agy-sess-88", "cwd": str(tmp_path)}, "SessionStart", "agy-sess-88", "tok", )
    assert plan_cli.latest_active_task(root=tmp_path) == "policy-645"
    guard._session_start_output({"hook_event_name": "PreCompact", "session_id": "agy-sess-88", "cwd": str(tmp_path)}, "PreCompact", "agy-sess-88", "tok", )
    assert plan_cli.latest_active_task(root=tmp_path) == "policy-645"


# 8. Issue #674: Unified Grok Build / Cursor plan & todo_write mirroring parity
def test_issue_674_unified_grok_cursor_plan_mirroring(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _iso_tasks(tmp_path, monkeypatch)
    (tmp_path / ".chaos-engine").mkdir()
    kernel = _load(hooks_root(ROOT) / "kernel.py", "ce_epic674_kernel")
    matchers = json.loads((hooks_root(ROOT) / "matchers.json").read_text(encoding="utf-8"))
    obs_re = re.compile("(?:" + "|".join(matchers["observational"]) + ")", re.I)

    # (a) Every tool in kernel._TODO_TOOLS must match matchers.json["observational"]
    for tool_name in sorted(kernel._TODO_TOOLS):
        assert obs_re.fullmatch(tool_name), f"{tool_name!r} missing from matchers.json['observational']"
        assert tool_name.casefold() in plan_model._FULL_LIST_TODO_TOOLS_FOLDED or tool_name.casefold() in {"taskcreate", "taskupdate"}

    # (b) todo_write: merge=false create, merge=true single-step update, cancelled/canceled -> skipped
    guard_clear_payload = {
        "merge": False,
        "title": "Unified Grok Fix",
        "todos": [{"id": "1", "content": "Inspect matcher", "status": "completed"}, {"id": "2", "content": "Patch plan_model", "status": "in_progress"}, {"id": "3", "content": "Verify tests", "status": "pending"}, ],
    }
    assert kernel.mirror_todo_tool("todo_write", guard_clear_payload, session_id="grok-u1") is True
    loaded = plan_model.load("session-grok-u1")
    assert loaded["goal"] == "Unified Grok Fix"
    assert [s["status"] for s in loaded["steps"]] == ["done", "in_progress", "pending"]

    assert kernel.mirror_todo_tool("todo_write", {"merge": True, "todos": [{"id": "2", "status": "cancelled"}]}, session_id="grok-u1", ) is True
    loaded = plan_model.load("session-grok-u1")
    assert [s["status"] for s in loaded["steps"]] == ["done", "skipped", "pending"]

    assert kernel.mirror_todo_tool("cursor/update_todos", {"merge": True, "todos": [{"id": "3", "content": "Verify tests", "status": "canceled"}]}, session_id="grok-u1", ) is True
    loaded = plan_model.load("session-grok-u1")
    assert [s["status"] for s in loaded["steps"]] == ["done", "skipped", "skipped"]

    # (c) create_plan / CreatePlan / cursor/create_plan with Markdown-only plan string
    for tool_name, sid in (("create_plan", "grok-cp1"), ("CreatePlan", "grok-cp2"), ("cursor/create_plan", "grok-cp3"), ("plan_write", "grok-pw1"), ):
        sub = tmp_path / sid
        sub.mkdir()
        _iso_tasks(sub, monkeypatch)
        ok = kernel.mirror_todo_tool(tool_name, {"name": f"Plan {sid}", "plan": "---\nname: Ignored\n---\n- [x] Step A\n- [ ] Step B\n"}, session_id=sid, )
        assert ok is True
        cp_plan = plan_model.load(f"session-{sid}")
        assert cp_plan["goal"] == f"Plan {sid}"
        assert [s["status"] for s in cp_plan["steps"]] == ["done", "pending"]

    # (d) set_steps / update_steps (Antigravity-style steps list)
    for tool_name, sid in (("set_steps", "agy-ss1"), ("update_steps", "agy-us1")):
        sub = tmp_path / sid
        sub.mkdir()
        _iso_tasks(sub, monkeypatch)
        ok = kernel.mirror_todo_tool(tool_name, {"steps": [{"title": "Step One", "status": "done"}, {"title": "Step Two", "status": "in_progress"}]}, session_id=sid, )
        assert ok is True
        st_plan = plan_model.load(f"session-{sid}")
        assert [s["status"] for s in st_plan["steps"]] == ["done", "in_progress"]

    # (e) Write / write_file fallback for .cursor/plans/*.plan.md and .grok/plans/*.plan.md
    for tool_name, rel_path, sid in (("Write", ".cursor/plans/auth-fix.plan.md", "planmd-cur"), ("write_file", ".grok/plans/api-ship.plan.md", "planmd-grk"), ):
        sub = tmp_path / sid
        sub.mkdir()
        _iso_tasks(sub, monkeypatch)
        ok = kernel.mirror_todo_tool(tool_name, {"file_path": str(sub / rel_path), "content": "# Plan Fallback\n- [x] First\n- [ ] Second\n"}, session_id=sid, )
        assert ok is True
        md_plan = plan_model.load(f"session-{sid}")
        assert [s["status"] for s in md_plan["steps"]] == ["done", "pending"]

    # (d) .cursor/plans/*.plan.md & .grok/plans/*.plan.md Write fallback (non-plan .md ignored)
    assert kernel.mirror_todo_tool("Write", {"file_path": "docs/notes.md", "content": "- [ ] Nope"}, session_id="grok-md") is False
    for tool_name, path, sid in (("Write", ".cursor/plans/fix-auth.plan.md", "grok-md1"), ("write_file", ".grok/plans/ship-it.plan.md", "grok-md2"), ):
        sub = tmp_path / sid
        sub.mkdir()
        _iso_tasks(sub, monkeypatch)
        assert kernel.mirror_todo_tool(tool_name, {"file_path": path, "content": "---\nname: Disk Plan\n---\n- [ ] Read\n- [x] Ship\n"}, session_id=sid, ) is True
        md_plan = plan_model.load(f"session-{sid}")
        assert [s["status"] for s in md_plan["steps"]] == ["pending", "done"]


# 9. Consolidated #668 hook stability tests (#673 Wave 1)
def _hook_env_668(tmp: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("CHAOS_ENGINE_")}
    env.update(
        {
            "TMPDIR": str(tmp),
            "TEMP": str(tmp),
            "TMP": str(tmp),
            "HOME": str(tmp / "home"),
            "XDG_STATE_HOME": str(tmp / "xdg-state"),
            "CHAOS_ENGINE_TASKS_DIR": str(tmp / "tasks"),
            "CHAOS_ENGINE_STORE_REFRESH": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    return env


def _run_hook_668(cwd: Path, event: dict, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(hooks_root(ROOT) / "guard.py")], input=json.dumps(event), capture_output=True, text=True, check=False, cwd=str(cwd), env=env, )


def test_hook_runtime_stability_668_stop_dedupe_and_nested_cwd(tmp_path: Path) -> None:
    import time

    project = tmp_path / "repo"
    ce_dir = project / ".chaos-engine"
    ce_dir.mkdir(parents=True)
    jobs = project / ".chaos-engine-state" / "jobs"
    for name, cmd in (("bg-1", "server"),):
        (jobs / name).mkdir(parents=True)
        (jobs / name / "lease.json").write_text(json.dumps({"state": "running", "pid": os.getpid(), "command": cmd, "heartbeat_at": time.time(), "stale_s": 3600}), encoding="utf-8", )
    env = _hook_env_668(tmp_path)
    event = {"hook_event_name": "Stop", "session_id": "stop-dedupe-1", "cwd": str(project)}
    first = _run_hook_668(project, event, env)
    assert first.returncode == 0 and "Background tasks still running" in first.stdout
    second = _run_hook_668(project, event, env)
    assert second.returncode == 0 and second.stdout.strip() == "{}"

    (jobs / "bg-2").mkdir(parents=True)
    (jobs / "bg-2" / "lease.json").write_text(json.dumps({"state": "running", "pid": os.getpid(), "command": "worker", "heartbeat_at": time.time(), "stale_s": 3600}), encoding="utf-8", )
    retry = _run_hook_668(project, {**event, "stop_hook_active": True}, env)
    assert retry.returncode == 0 and retry.stdout.strip() == "{}"

    # Nested .chaos-engine cwd writes state to project root + verify_install names drift path
    entry_gate = _load(hooks_root(ROOT) / "entry_gate.py", "ce_entry_gate_668")
    entry_gate.mark_entrypoint_acked("nested-cwd-sess", root=project)
    res = _run_hook_668(
        ce_dir,
        {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "rm -rf /tmp/nonexistent-deny-test"}, "session_id": "nested-cwd-sess", "tool_use_id": "call-nested-1", "cwd": str(ce_dir), },
        env,
    )
    assert res.returncode == 0 and not (ce_dir / ".chaos-engine-state").exists() and (project / ".chaos-engine-state").is_dir()

    install_mod = _load(installer_entry(ROOT, "install.py"), "ce_install_668_drift")
    (ce_dir / "manifest.json").write_text(
        json.dumps({"schemaVersion": install_mod.SCHEMA_VERSION, "source": {"kind": "local", "commit": "a" * 40}, "distribution": {"id": "portable", "policySha256": "0" * 64}, "hostToken": "0" * 64, "files": {}}) + "\n",
        encoding="utf-8",
    )
    (ce_dir / ".chaos-engine-state").mkdir(parents=True)
    (ce_dir / ".chaos-engine-state" / "rogue.txt").write_text("x\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\.chaos-engine-state/rogue\.txt"):
        install_mod.verify_install(ce_dir)


def test_hook_runtime_stability_668_delegation_paths_and_cp1252(tmp_path: Path) -> None:
    import time

    gate = _load(hooks_root(ROOT) / "delegation_gate.py", "ce_delegation_gate_668")
    project = tmp_path / "repo"
    (project / ".chaos-engine").mkdir(parents=True)
    (project / ".chaos-engine" / "tool.py").write_text('"""Tool"""\nwith open("foo/bar.py", "w") as f:\n    f.write("x")\n', encoding="utf-8")
    (project / ".chaos-engine-state").mkdir(parents=True)
    gate.writer_block("Bash", {"command": "python3 .chaos-engine/tool.py entry --full"}, ("python3 .chaos-engine/tool.py entry --full",), project, session_id="sess-a")
    assert not (project / ".chaos-engine-state" / "direct-edits.jsonl").exists()
    assert gate._script_product_paths('open(".chaos-engine/tool.py", "w"); open(".chaos-engine-state/x.txt", "w"); open("src/app.py", "w")', project) == [(project / "src" / "app.py").resolve().as_posix()]
    gate._log_direct(project, ["src/a.py"], session_id="sess-a")
    gate._log_direct(project, ["src/b.py"], session_id="sess-b")
    with (project / ".chaos-engine-state" / "direct-edits.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"rung": "direct", "line": "rung=direct src/old.py", "recorded_at": time.time() - (gate.TTL_SECONDS + 100), "session_id": "sess-a"}) + "\n")
    summary_a = gate.stop_summary(project, session_id="sess-a")
    assert "direct edits: 1" in summary_a and "src/a.py" in summary_a and "src/b.py" not in summary_a and "src/old.py" not in summary_a

    # CP1252 stdout check
    env = {**_hook_env_668(tmp_path), "PYTHONIOENCODING": "cp1252"}
    tool_py = str(tool_entry(ROOT))
    assert subprocess.run([sys.executable, tool_py, "entry", "--full"], cwd=str(ROOT), env=env, capture_output=True, check=False).returncode == 0
    assert subprocess.run([sys.executable, tool_py, "plan", "new", "cp1252-test", "--from-md", "/dev/stdin"], input="- [ ] Verify → Unicode ✓ box ╭─\n", cwd=str(ROOT), env=env, capture_output=True, text=True, check=False).returncode == 0
    assert subprocess.run([sys.executable, tool_py, "plan", "show", "cp1252-test", "--format", "term"], cwd=str(ROOT), env=env, capture_output=True, check=False).returncode == 0
