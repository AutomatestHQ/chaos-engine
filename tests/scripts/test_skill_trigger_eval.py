#!/usr/bin/env python3
"""Tests for zero-LLM skill trigger, near-miss & collision evaluator (#975)."""

from __future__ import annotations

import json
import shutil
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


def test_repo_skill_trigger_eval_passes_without_mutating_mirror_state(tmp_path: Path) -> None:
    mirror = tmp_path / "mirror"
    shutil.copytree(REPO / "harness" / "skills", mirror / "harness" / "skills")
    idx_dst = mirror / "harness" / "manifests" / "harness-index.json"
    idx_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO / "harness" / "manifests" / "harness-index.json", idx_dst)
    (mirror / ".chaos-engine-state").mkdir()
    (mirror / "graphify-out").mkdir()
    (mirror / ".chaos-engine-user").mkdir()
    skills_before = _snap_dir(mirror / "harness" / "skills")
    manifests_before = _snap_dir(mirror / "harness" / "manifests")
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(mirror), "--json"],
        cwd=tmp_path,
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
    assert _snap_dir(mirror / ".chaos-engine-state") == {}
    assert _snap_dir(mirror / "graphify-out") == {}
    assert _snap_dir(mirror / ".chaos-engine-user") == {}
    assert _snap_dir(mirror / "harness" / "skills") == skills_before
    assert _snap_dir(mirror / "harness" / "manifests") == manifests_before


def test_colliding_fixture_catches_rank2_and_collisions(tmp_path: Path) -> None:
    skills = tmp_path / "skills"
    for slug in ("alpha-tool", "beta-tool", "gamma-tool"):
        d = skills / slug
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            f"---\nname: {slug}\ndescription: Shared audit review deploy helper for tasks.\n---\n",
            encoding="utf-8",
        )
    # Symlinked dir escaping skills/ must be ignored during staging and indexing.
    outside = tmp_path / "outside-evil"
    outside.mkdir()
    (outside / "SKILL.md").write_text("---\nname: evil-escape\ndescription: shared audit review deploy helper\n---\n", encoding="utf-8")
    symlink_note = ""
    try:
        (skills / "evil-escape").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        symlink_note = str(exc)
    corpus = tmp_path / "corpus.json"
    corpus.write_text(
        json.dumps({
            "schemaVersion": 1,
            "cases": [
                {"id": "c1", "split": "train", "skill": "beta-tool", "should_trigger": False, "query": "shared audit review deploy helper"},
                {"id": "c2", "split": "holdout", "skill": "gamma-tool", "should_trigger": True, "query": "gamma-tool helper"},
            ],
        }),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path), "--corpus", str(corpus), "--max-collisions", "1", "--json"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1, symlink_note
    report = json.loads(proc.stdout)
    assert report["ok"] is False
    assert report["skill_count"] == 3
    assert report["holdout_score"] == 1.0
    assert report["per_skill"]["beta-tool"]["fp"] == 1
    assert any(f["id"] == "c1" and f["ranked"][1] == "beta-tool" for f in report["failures"])
    assert report["collision_count"] >= 4
    assert any("collisions" in r for r in report["reasons"])
    assert any("train_score" in r for r in report["reasons"])
    bad = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path), "--corpus", str(corpus), "--min-train", "nan"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 2
