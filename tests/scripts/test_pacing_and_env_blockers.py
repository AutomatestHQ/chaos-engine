"""Tests for #1019 Slice 2: honest wall-clock pacing & structured env blockers."""

from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT, _rt  # noqa: E402

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(ROOT / "harness" / "hooks"))

import continuation_gate  # noqa: E402
from runtime import meta_optimize, task_ledger  # noqa: E402


def test_pacing_snapshot_directives_and_low_token_suppression(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "tasks"))
    task_ledger.record("p1", "init", next_action="go", workdir=str(tmp_path), start=True)
    base = task_ledger.session_start(task_ledger.entries("p1"))
    assert base is not None
    early = task_ledger.pacing_snapshot(tmp_path, task="p1", budget_minutes=30, token_budget=6000, now=base + 600)
    assert early["pacing_directive"] == "use_available_resources"
    assert early["suppress_token_countdown"] is True
    mid = task_ledger.pacing_snapshot(tmp_path, task="p1", budget_minutes=30, token_budget=40000, now=base + 1500)
    assert mid["pacing_directive"] == "converge_and_verify"
    assert mid["suppress_token_countdown"] is False
    late = task_ledger.pacing_snapshot(tmp_path, task="p1", budget_minutes=30, now=base + 1750)
    assert late["pacing_directive"] == "checkpoint_handoff"
    assert continuation_gate.format_pacing_context(early, prev_ratio=0.30) == ""
    line = continuation_gate.format_pacing_context(mid, iterations_used=6, max_iterations=25, prev_ratio=0.70)
    assert line.startswith("[ce-pacing ") and "mode=converge_and_verify" in line
    handoff_line = continuation_gate.format_pacing_context(late, iterations_used=9, max_iterations=25, prev_ratio=0.91)
    assert "mode=checkpoint_handoff" in handoff_line


def test_env_blocker_redacts_secrets_and_meta_optimize_prioritizes_infra(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        task_ledger.record_environment_blocker(tmp_path, kind="unknown", tool_name="x", detail="y")
    row = task_ledger.record_environment_blocker(
        tmp_path, kind="bad_credential", tool_name="gh", detail="x" * 495 + " Bearer abcdef1234567890"
    )
    assert "abcdef1234567890" not in row["detail"]
    row2 = task_ledger.record_environment_blocker(
        tmp_path, kind="bad_credential", tool_name="gh", detail='token=ghp_1234567890abcdef password = "hunter2"'
    )
    assert "ghp_" not in row2["detail"] and "hunter2" not in row2["detail"] and "[REDACTED]" in row2["detail"]
    log = tmp_path / ".chaos-engine-state" / "env-blockers.jsonl"
    assert json.loads(_rt(log).splitlines()[0])["kind"] == "bad_credential"
    doc = meta_optimize.review(tmp_path)
    assert doc["envBlockers"]["count"] == 2
    assert doc["issueCandidates"][0]["source"] == "env-blockers"
    assert doc["issueCandidates"][0]["track"] == "infra"
