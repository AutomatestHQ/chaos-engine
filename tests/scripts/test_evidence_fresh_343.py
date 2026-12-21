"""File evidence freshness and screenshot bytes (#343)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402
sys.path.insert(0, str(runtime_root(ROOT)))

import plan_gate  # noqa: E402
import plan_model  # noqa: E402
import pre_done_review  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"png"
JPEG = b"\xff\xd8\xff" + b"jpg"

def _plan(steps: list[dict]) -> dict:
    return {
        "schema": plan_model.SCHEMA,
        "task": "sample",
        "goal": "",
        "explanation": "",
        "revision": 1,
        "approval": {"required": False, "state": "approved", "revision": 1, "by": "owner", "at": "", "ref": "", "comments": [], },
        "steps": steps,
        "walkthrough": "walked",
    }

def _done(evidence: list[dict], note: str = "") -> dict:
    return {"id": "s1", "title": "Prove", "status": "done", "verify": [{"kind": "test", "spec": "pytest"}], "evidence": evidence, "note": note, }

def _obs(tmp: Path, evidence: list[dict], *, note: str = "", task_start: float | None = 0) -> dict:
    body = {"proof_required": False, "project_root": str(tmp), "evidence_dir": str(tmp / "evidence"), "plan": _plan([_done(evidence, note)]), }
    if task_start is not None:
        body["task_start"] = task_start
    return body

def test_file_evidence_records_utc_and_head(tmp_path: Path):
    log = tmp_path / "run.log"
    log.write_text("ok\nexit: 0\n", encoding="utf-8")
    item = plan_model.build_evidence(f"command:{log.name}", tmp_path)
    assert item["sha256"]
    assert item["recordedAt"].endswith("Z")
    assert "T" in item["recordedAt"]
    assert isinstance(item["headSha"], str) and item["headSha"]

def test_missing_file_or_digest_fails_and_fresh_log_passes(tmp_path: Path):
    log = tmp_path / "run.log"
    log.write_text("ok\nexit: 0\n", encoding="utf-8")
    os.utime(log, (10, 10))
    fresh = plan_model.build_evidence(f"command:{log.name}", tmp_path)
    assert plan_gate.evidence_findings(_obs(tmp_path, [fresh], task_start=1)) == []
    assert pre_done_review.mechanical_problems(_obs(tmp_path, [fresh], task_start=1)) == []

    missing = dict(fresh)
    missing["ref"] = "gone.log"
    missed = plan_gate.evidence_findings(_obs(tmp_path, [missing], task_start=1))
    assert any("missing" in item for item in missed)

    undigested = {key: value for key, value in fresh.items() if key != "sha256"}
    bare = plan_gate.evidence_findings(_obs(tmp_path, [undigested], task_start=1))
    assert any("sha256" in item for item in bare)

    os.utime(log, (10, 10))
    stale = plan_gate.evidence_findings(_obs(tmp_path, [fresh], task_start=10_000))
    assert any("mtime" in item for item in stale)

def test_no_evidence_waiver_passes_and_is_listed(tmp_path: Path):
    obs = _obs(tmp_path, [], note="no-evidence: fixture", task_start=1)
    assert plan_gate.evidence_findings(obs) == []
    assert pre_done_review.mechanical_problems(obs) == []
    assert any(line.startswith("no-evidence:") for line in plan_gate.listed_evidence(obs))

def test_screenshot_bytes_and_location(tmp_path: Path):
    folder = tmp_path / "evidence"
    folder.mkdir()
    good = folder / "ok.png"
    good.write_bytes(PNG)
    os.utime(good, (10, 10))
    shot = plan_model.build_evidence(f"screenshot:{good}", tmp_path)
    assert plan_gate.evidence_findings(_obs(tmp_path, [shot], task_start=1)) == []

    jpeg = folder / "ok.jpg"
    jpeg.write_bytes(JPEG)
    os.utime(jpeg, (10, 10))
    jpeg_item = plan_model.build_evidence(f"screenshot:{jpeg}", tmp_path)
    assert plan_gate.evidence_findings(_obs(tmp_path, [jpeg_item], task_start=1)) == []

    text = folder / "notes.png"
    text.write_bytes(b"hello")
    os.utime(text, (10, 10))
    text_item = plan_model.build_evidence(f"screenshot:{text}", tmp_path)
    assert any("magic" in item or "PNG" in item or "JPEG" in item for item in plan_gate.evidence_findings(_obs(tmp_path, [text_item], task_start=1)))

    empty = folder / "empty.png"
    empty.write_bytes(b"")
    os.utime(empty, (10, 10))
    empty_item = plan_model.build_evidence(f"screenshot:{empty}", tmp_path)
    assert any("zero" in item for item in plan_gate.evidence_findings(_obs(tmp_path, [empty_item], task_start=1)))

    outside = tmp_path.parent / f"outside-{tmp_path.name}.png"
    outside.write_bytes(PNG)
    try:
        os.utime(outside, (10, 10))
        outside_item = plan_model.build_evidence(f"screenshot:{outside}", tmp_path)
        placed = plan_gate.evidence_findings(_obs(tmp_path, [outside_item], task_start=1))
        assert any("outside" in item for item in placed)
    finally:
        outside.unlink(missing_ok=True)

def test_ledger_start_sha_mismatch_and_nondict(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "tasks"))
    monkeypatch.chdir(tmp_path)
    import task_ledger

    log = tmp_path / "run.log"
    log.write_text("ok\nexit: 0\n", encoding="utf-8")
    os.utime(log, (10, 10))
    item = plan_model.build_evidence(f"command:{log.name}", tmp_path)
    plan = _plan([_done([item])])
    plan_model.save(plan)

    omitted = {"project_root": str(tmp_path), "task": "sample", "plan": plan}
    missing_start = plan_gate.evidence_findings(omitted)
    assert any("task start" in line for line in missing_start)
    assert plan_gate.gate("sample") == 1
    assert any("task start" in line for line in pre_done_review.mechanical_problems(omitted))

    task_ledger.record("sample", "begin", start=True, now=10_000)
    stale = plan_gate.evidence_findings(omitted)
    assert any("mtime" in line for line in stale)
    assert plan_gate.gate("sample") == 1
    assert any("mtime" in line for line in pre_done_review.mechanical_problems(omitted))

    task_ledger.record("fresh-task", "begin", start=True, now=1)
    mismatched = dict(item)
    mismatched["sha256"] = "0" * 64
    bad = _plan([_done([mismatched])])
    bad["task"] = "fresh-task"
    plan_model.save(bad)
    digest = plan_gate.evidence_findings({"project_root": str(tmp_path), "task": "fresh-task", "plan": bad})
    assert any("sha" in line for line in digest)
    assert plan_gate.gate("fresh-task") == 1

    bare = _plan([_done(["command:run.log"])])  # type: ignore[arg-type]
    nondict = plan_gate.evidence_findings({"project_root": str(tmp_path), "plan": bare, "task_start": 1})
    assert any("no evidence" in line for line in nondict)
    pre = pre_done_review.mechanical_problems({"project_root": str(tmp_path), "plan": bare, "task_start": 1})
    assert any("no evidence" in line for line in pre)

def test_recorded_at_when_mtime_is_unavailable(tmp_path: Path, monkeypatch):
    log = tmp_path / "run.log"
    log.write_text("ok\n", encoding="utf-8")
    item = plan_model.build_evidence(f"command:{log.name}", tmp_path)
    item["recordedAt"] = "1999-01-01T00:00:00Z"
    monkeypatch.setattr(plan_gate, "_mtime", lambda path: None)
    found = plan_gate.evidence_findings(_obs(tmp_path, [item], task_start=1_700_000_000))
    assert any("recordedAt" in line for line in found)
