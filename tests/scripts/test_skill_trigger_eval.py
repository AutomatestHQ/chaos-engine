#!/usr/bin/env python3
"""Tests for zero-LLM skill trigger, near-miss & collision evaluator (#975)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "evals" / "skill_trigger_eval.py"


def _snap_dir(path: Path) -> dict[str, tuple[int, int]]:
    if not path.is_dir():
        return {}
    return {
        p.relative_to(path).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(path.rglob("*"))
        if p.is_file()
    }


def test_repo_skill_trigger_eval_passes_without_mutating_live_state() -> None:
    state_before = _snap_dir(REPO / ".chaos-engine-state")
    graph_before = _snap_dir(REPO / "graphify-out")
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--json"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(proc.stdout)
    assert report["ok"] is True
    assert report["train_score"] >= 0.85
    assert report["holdout_score"] >= 0.85
    assert report["collision_count"] <= 3
    assert report["skill_count"] >= 28
    assert _snap_dir(REPO / ".chaos-engine-state") == state_before
    assert _snap_dir(REPO / "graphify-out") == graph_before


def test_colliding_fixture_exits_nonzero(tmp_path: Path) -> None:
    skills = tmp_path / "skills"
    for slug in ("alpha-tool", "beta-tool", "gamma-tool"):
        d = skills / slug
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            f"---\nname: {slug}\ndescription: Shared audit review deploy helper for tasks.\n---\n",
            encoding="utf-8",
        )
    corpus = tmp_path / "corpus.json"
    corpus.write_text(
        json.dumps({
            "schemaVersion": 1,
            "cases": [
                {"id": "c1", "split": "train", "skill": "alpha-tool", "should_trigger": false_val, "query": "shared audit review deploy helper"}
                for false_val in (False,)
            ] + [
                {"id": "c2", "split": "holdout", "skill": "beta-tool", "should_trigger": True, "query": "beta-tool helper"},
            ],
        }),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path), "--corpus", str(corpus), "--max-collisions", "1", "--json"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    report = json.loads(proc.stdout)
    assert report["ok"] is False
    assert report["collision_count"] >= 4
    assert any("collisions" in r for r in report["reasons"])
    assert any("train_score" in r for r in report["reasons"])
