"""Issue #620: schedule preflight timezone read-back.

VERIFY: python3 -m pytest -q tests/scripts/test_issue_620_schedule_tz.py
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PREFLIGHT = ROOT / "addons" / "owned-channel-comms" / "scripts" / "preflight.py"
SKILL = ROOT / "addons" / "owned-channel-comms" / "SKILL.md"

def _load():
    spec = importlib.util.spec_from_file_location("ce_issue_620_preflight", PREFLIGHT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def test_mismatch_over_60s_fails():
    mod = _load()
    result = mod.validate_schedule(local_time="2099-06-15T14:30:00", local_zone="America/New_York", scheduler_zone="Europe/London", scheduler_entry="2099-06-15T14:30:00", )
    assert result["status"] == "FAIL"
    assert any(f["code"] == "timezone-mismatch" for f in result["findings"])
    assert result["scheduled_utc"]

def test_past_fails():
    mod = _load()
    result = mod.validate_schedule(local_time="2020-01-01T00:00:00", local_zone="UTC", scheduler_zone="UTC", scheduler_entry="2020-01-01T00:00:00", )
    assert result["status"] == "FAIL"
    assert any(f["code"] == "scheduled-in-past" for f in result["findings"])

def test_missing_scheduler_zone_fails():
    mod = _load()
    result = mod.validate_schedule(local_time="2099-06-15T14:30:00", local_zone="America/New_York", scheduler_zone="", scheduler_entry="2099-06-15T18:30:00", )
    assert result["status"] == "FAIL"
    assert any(f["code"] == "scheduler-zone-missing" for f in result["findings"])
    assert result["scheduled_utc"] is None

def test_happy_pass_exposes_utc_and_owner_zone():
    mod = _load()
    result = mod.validate_schedule(local_time="2099-06-15T14:30:00", local_zone="America/New_York", scheduler_zone="UTC", scheduler_entry="2099-06-15T18:30:00", )
    assert result["status"] == "PASS"
    assert result["findings"] == []
    assert result["scheduled_utc"]
    assert "2099-06-15" in result["scheduled_utc"]
    assert result["owner_zone"] == "America/New_York"
    assert result["owner_local"]
    skill = SKILL.read_text(encoding="utf-8")
    assert "scheduled_utc" in skill
    assert "owner_zone" in skill
    assert "Read-back" in skill
