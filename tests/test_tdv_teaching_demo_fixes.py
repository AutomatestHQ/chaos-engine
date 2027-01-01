#!/usr/bin/env python3
"""Regression tests for TDV-CE-E1 (#1522, #1523)."""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "harness" / "runtime"
HOOKS = ROOT / "harness" / "hooks"
if str(RUNTIME) not in sys.path:
    sys.path.insert(0, str(RUNTIME))

import explore  # noqa: E402
import plan_cli  # noqa: E402
import plan_model  # noqa: E402
import plan_sticky  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_explore_skips_and_ci(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text('{"dependencies":{"react":"19.0.0"}}', encoding="utf-8")
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text("name: CI\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ci.yml").write_text("not-actions: true\n", encoding="utf-8")
    (tmp_path / ".chaos-engine").mkdir()
    (tmp_path / ".chaos-engine" / "package.json").write_text('{"dependencies":{"pollute":"1.0.0"}}', encoding="utf-8")
    (tmp_path / ".grok").mkdir()
    (tmp_path / ".grok" / "package.json").write_text('{"dependencies":{"grok-pollute":"1.0.0"}}', encoding="utf-8")
    (tmp_path / "plugins" / "chaos-engine").mkdir(parents=True)
    (tmp_path / "plugins" / "chaos-engine" / "package.json").write_text(
        '{"dependencies":{"first-party-pollute":"1.0.0"}}', encoding="utf-8"
    )
    (tmp_path / "plugins" / "user-app").mkdir(parents=True)
    (tmp_path / "plugins" / "user-app" / "package.json").write_text(
        '{"dependencies":{"user-kept":"2.0.0"}}', encoding="utf-8"
    )

    items = explore.inventory(tmp_path)
    names = {item["name"] for item in items}
    evidences = {item["evidence"] for item in items}
    assert "react" in names
    assert "user-kept" in names
    assert "pollute" not in names
    assert "grok-pollute" not in names
    assert "first-party-pollute" not in names
    assert ".github/workflows/ci.yml" in evidences
    assert "docs/ci.yml" not in evidences


def test_plan_terminal_sticky(tmp_path: Path) -> None:
    tasks_dir = tmp_path / "tasks"
    repo = tmp_path / "repo"
    tasks_dir.mkdir()
    repo.mkdir()
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_TASKS_DIR": str(tasks_dir), "CODEX_THREAD_ID": ""}):
        plan_model.save(plan_model.fresh_plan("done-task", [plan_model.blank_step("s1", "Done", "done")], now=10.0))
        plan_sticky.write_plan_owner(tasks_dir, "done-task", root=repo, explicit_root=True)
        assert plan_cli.latest_active_task(root=repo) is None
        assert plan_cli.latest_active_task(root=repo, include_terminal=True) == "done-task"

        custom_dir = tmp_path / "custom"
        custom_dir.mkdir()
        assert plan_sticky.plan_matches_root(custom_dir, "missing-owner", repo, fail_closed=True) is False
        assert plan_sticky.plan_matches_root(custom_dir, "missing-owner", repo, fail_closed=False) is True


def test_svg_xmlns(tmp_path: Path) -> None:
    qc = _load("caliber_v21_qc_tdv", ROOT / "addons" / "design-qc" / "scripts" / "caliber_v21_qc.py")
    html_ok = tmp_path / "ok.html"
    html_ok.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        'width="24" height="24" viewBox="0 0 24 24"><rect width="24" height="24"/></svg>',
        encoding="utf-8",
    )
    findings_ok: list[tuple[object, ...]] = []
    auditor = qc._HTMLAuditor("ok.html", lambda *a: findings_ok.append(a))
    auditor.feed(html_ok.read_text(encoding="utf-8"))
    assert findings_ok == []

    html_bad = tmp_path / "bad.html"
    html_bad.write_text(
        '<svg xmlns:evil="https://evil.example/ns" width="24" height="24" viewBox="0 0 24 24"></svg>',
        encoding="utf-8",
    )
    findings_bad: list[tuple[object, ...]] = []
    auditor_bad = qc._HTMLAuditor("bad.html", lambda *a: findings_bad.append(a))
    auditor_bad.feed(html_bad.read_text(encoding="utf-8"))
    assert any("namespace" in str(f).lower() or "xmlns" in str(f).lower() for f in findings_bad)


def test_note_hook_time_skips_unset_event(tmp_path: Path) -> None:
    launch = _load("launch_tdv", HOOKS / "launch.py")
    calls: list[tuple[object, ...]] = []
    launch._HOOK_NOTE.update({"event": "", "started": 1.0, "done": False})
    with mock.patch.object(launch, "_project_root", return_value=tmp_path), mock.patch.object(
        launch, "record_hook_time", side_effect=lambda *a: calls.append(a)
    ):
        launch.note_hook_time()
    assert calls == []
