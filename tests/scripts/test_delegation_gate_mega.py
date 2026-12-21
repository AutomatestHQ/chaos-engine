"""#634 writer tier audit, #625 delegation plan seed, #629 companion flags."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from harness.runtime import plan_model

ROOT = Path(__file__).resolve().parents[2]

def _gate():
    path = ROOT / "harness" / "hooks" / "delegation_gate.py"
    spec = importlib.util.spec_from_file_location("delegation_gate_mega", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

GATE = _gate()

BRIEF = """# Goal
ship
# File scope
harness/hooks/delegation_gate.py
# Preserve
receipt schema
# Acceptance
tier, seed, flags
# Test command
python3 -m pytest -q tests/scripts/test_delegation_gate_mega.py
# Stop
stop when verify passes
"""

FLAGS = "Companions: caveman=ultra; ponytail=ultra; radio silence.\n"

def _iso(tmp_path, monkeypatch, task):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "tasks"))
    monkeypatch.setenv("CHAOS_ENGINE_PLAN_TASK", task)
    monkeypatch.delenv("CHAOS_ENGINE_PLAN_PANE_AUTO", raising=False)
    root = tmp_path / "repo"
    (root / ".chaos-engine").mkdir(parents=True)
    return root

def _brief(root: Path, body: str) -> Path:
    path = root / "brief.md"
    path.write_text(BRIEF + body, encoding="utf-8")
    return path

def _record(root: Path, brief: Path, *extra: str) -> dict:
    code = GATE.main(["record", "--rung", "paid", "--effort", "low", "--free", "too-complex", "--why", "bounded writer", "--brief", str(brief), "--root", str(root), *extra, ])
    assert code == 0
    return json.loads(GATE.receipt_path(root).read_text(encoding="utf-8"))

def _step(task, step_id):
    plan = plan_model.load(task)
    assert plan is not None
    return [item for item in plan["steps"] if item["id"] == step_id][0]

def _prompt(extra=""):
    return ("Implement the parser. You are a micro-worker. " "ce_load: required. " "Before the edit, run: python3 .chaos-engine/tool.py entry --worker. " + extra)

def test_receipt_records_low_then_escalation(tmp_path, monkeypatch):
    root = _iso(tmp_path, monkeypatch, "mega-p-tier")
    brief = _brief(root, FLAGS)
    low = _record(root, brief)
    assert low["writer_tier"] == "low"
    assert low["escalation_reason"] == "initial-low"
    assert low["tier"] == "cheapest"
    escalated = _record(root, brief, "--escalated", "--prior", "attempt failed")
    assert escalated["writer_tier"] == "medium"
    assert escalated["escalation_reason"] == "escalated-after-fail"
    complex_scope = _record(root, brief, "--complex-scope")
    assert complex_scope["writer_tier"] == "high"
    assert complex_scope["escalation_reason"] == "complex-scope"

def test_gate_blocks_unnecessary_top_tier_only(tmp_path, monkeypatch):
    root = _iso(tmp_path, monkeypatch, "mega-p-audit")
    brief = _brief(root, FLAGS)
    _record(root, brief, "--writer-tier", "high", "--escalation-reason", "initial-low")
    denied = GATE.writer_block("Task", {"subagent_type": "worker", "model": "high", "description": "parser", "prompt": _prompt()}, (), root, )
    assert denied and "unnecessary top-tier" in denied
    _record(root, brief, "--complex-scope")
    allowed = GATE.writer_block("Task", {"subagent_type": "worker", "model": "high", "description": "parser", "prompt": _prompt()}, (), root, )
    assert allowed is None

def test_dispatch_seeds_and_stop_marks_done_or_failed(tmp_path, monkeypatch):
    root = _iso(tmp_path, monkeypatch, "mega-p-seed")
    brief = _brief(root, FLAGS)
    receipt = _record(root, brief)
    step = _step("mega-p-seed", receipt["plan_step"])
    assert step["status"] == "in_progress"
    assert step["activeText"] == f"writer/{brief.name}"
    GATE.writer_block("Task", {"subagent_type": "worker", "description": "parser", "prompt": _prompt()}, (), root, )
    step = _step("mega-p-seed", receipt["plan_step"])
    assert step["status"] == "in_progress"
    assert step["activeText"]
    GATE.begin_diff(root, "Task", {"subagent_type": "worker", "prompt": _prompt("Implement the file.\n")}, ())
    GATE.finish_diff(root, "Task", {"subagent_type": "worker", "prompt": _prompt("Implement the file.\n")}, ())
    assert _step("mega-p-seed", receipt["plan_step"])["status"] == "done"
    receipt = _record(root, brief)
    GATE.note_subagent_stop(root, failed=True)
    assert _step("mega-p-seed", receipt["plan_step"])["status"] == "failed"

def test_micro_worker_companion_flags(tmp_path, monkeypatch):
    root = _iso(tmp_path, monkeypatch, "mega-p-flags")
    missing = _brief(root, "")
    _record(root, missing)
    allowed = GATE.writer_block("Task", {"subagent_type": "worker", "description": "parser", "prompt": _prompt()}, (), root, )
    assert allowed is None
    stamped = missing.read_text(encoding="utf-8").casefold()
    assert "caveman=ultra" in stamped
    assert "ponytail=ultra" in stamped
    assert "radio silence" in stamped
    opted_out = _brief(root, "stop caveman\n")
    _record(root, opted_out)
    denied = GATE.writer_block("Task", {"subagent_type": "worker", "description": "parser", "prompt": _prompt()}, (), root, )
    assert denied and "caveman=ultra" in denied
