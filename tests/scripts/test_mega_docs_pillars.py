"""#625 docs/doctor, #629 budget-safe pillars, #634 one lowest-tier sentence."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry, manifest_path, references_root, skills_root, tool_entry  # noqa: E402

HOSTS = ("claude", "codex", "copilot", "gemini", "grok", "opencode", "cursor", "grok-bot", "openbot", "antigravity", )


def _skill() -> str:
    return (skills_root(ROOT) / "chaos-engine" / "SKILL.md").read_text(encoding="utf-8")


def _load_install():
    path = installer_entry(ROOT, "install.py")
    import importlib.util

    spec = importlib.util.spec_from_file_location("ce_mega_docs_install", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_pillars_and_one_lowest_tier_sentence() -> None:
    skill = _skill()
    folded = skill.casefold()
    assert "caveman=ultra" in folded
    assert "ponytail=ultra" in folded
    assert "radio silence" in folded
    assert "tool.py brain explain" in folded
    assert "tool.py retrieve --store mempalace" in folded
    assert "../brain-retrieval/SKILL.md" in skill
    assert "sticky task tracker is enabled by default" in folded
    assert "plan.pane_mode" in folded
    assert "active-checklist.md" in skill
    assert skill.count("### Delegation ladder") == 1
    assert skill.count("lowest viable tier") == 1
    card = (ROOT / "harness" / "companions" / "style-card.md").read_text(encoding="utf-8").casefold()
    assert "caveman=ultra" in card and "ponytail=ultra" in card and "radio silence" in card
    assert len(card.encode("utf-8")) <= 450
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8").casefold()
    for token in ("caveman=ultra", "ponytail=ultra", "radio silence", "memory", "mempalace", "graphify", "project wins", "sticky", ):
        assert token in agents
    for path in (ROOT / "llms.txt", ROOT / "README.md"):
        text = path.read_text(encoding="utf-8").casefold()
        assert "caveman=ultra" in text
        assert "project wins" in text
        assert "sticky" in text
    plans = (references_root(ROOT) / "visual-plans.md").read_text(encoding="utf-8")
    assert "plan.pane_mode" in plans and "gnome" in plans.casefold() and "active-checklist.md" in plans
    parity = json.loads((ROOT / "scripts/ci/agent_harness_parity.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in parity["capabilities"]}
    for cap in ("user_project_hook_dedupe", "entrypoint_hook_enforcement"):
        assert set(HOSTS) <= set(by_id[cap])


def test_doctor_rows_call_user_layer_helper(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    install = _load_install()
    project = tmp_path / "proj"
    skill = project / ".chaos-engine" / "skills" / "chaos-engine" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("skill\n", encoding="utf-8")
    home = tmp_path / "home"
    data = tmp_path / "data"
    monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(data))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CHAOS_ENGINE_PLAN_PANE_MODE", "split-only")
    monkeypatch.setenv("TMUX", "1")
    result: dict = {"status": "healthy", "components": {}}
    install.attach_dual_layer_doctor(result, project)
    install.attach_plan_tracker_doctor(result, project)
    assert result["status"] == "healthy"
    assert "project wins" in result["components"]["dual-layer"]["detail"]
    tracker = result["components"]["plan-tracker"]["detail"]
    assert "enabled=true" in tracker
    assert "pane_mode=split-only" in tracker
    assert "detected_terminal=tmux" in tracker
    assert "idle" in tracker
    source = (ROOT / "installer" / "install_parts" / "06.py").read_text(encoding="utf-8")
    assert "project_skill_wins" in source
    assert "user_layer.py" in source


def test_always_loaded_sum_within_8000(tmp_path: Path) -> None:
    env = os.environ.copy()
    for key, name in (("CHAOS_ENGINE_MEMPALACE", "palace"), ("CHAOS_ENGINE_GRAPHIFY_OUT", "graph"), ("CHAOS_ENGINE_STORE_REGISTRY", "registry"), ("CHAOS_ENGINE_TASKS_DIR", "tasks"), ):
        path = tmp_path / name
        path.mkdir()
        env[key] = str(path)
    home = tmp_path / "home"
    home.mkdir()
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env["CHAOS_ENGINE_USER_OVERLAY"] = str(tmp_path / "user-overlay-absent")
    entry = subprocess.check_output([sys.executable, str(tool_entry(ROOT)), "entry", "--full"], cwd=ROOT, env=env, )
    measured = (len(entry) + len((references_root(ROOT) / "bot-entry.md").read_bytes()) + len((ROOT / "AGENTS.md").read_bytes()))
    budget = json.loads(manifest_path(ROOT, "always-loaded-budget.json").read_text(encoding="utf-8"))
    assert measured <= 7200
    assert budget["bytes"] == measured
