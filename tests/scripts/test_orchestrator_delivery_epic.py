"""Tests for #634 W2-W4: Adv R1 auto on mega-PR push docs/helpers, full-scope CI fanout event, mid-cycle barrier state."""

from __future__ import annotations

import json
import importlib

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_delivery_cycle_has_adv_r1_mega_pr_push() -> None:
    """Acceptance 1: delivery-cycle.md has Adv R1 parallel with CI on mega-PR push."""
    path = ROOT / "harness" / "references" / "delivery-cycle.md"
    text = path.read_text(encoding="utf-8")
    assert "Adv R1" in text, "delivery-cycle.md must contain Adv R1"
    assert "mega-PR push" in text, "delivery-cycle.md must mention mega-PR push"
    assert "wait barrier" in text, "delivery-cycle.md must have wait barrier"
    assert "One reconcile" in text, "delivery-cycle.md must have One reconcile"
    assert "Adv R2" in text, "delivery-cycle.md must contain Adv R2"
    assert "CI analyst fan-out" in text, "delivery-cycle.md must have CI analyst fan-out"


def test_orchestrator_state_tracks_review1_ci_ci_analyst() -> None:
    """Acceptance 2: orchestrator_state tracks review1/ci/ci_analyst in orchestrator-cycle.json."""
    from harness.runtime.orchestrator_state import save, load

    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Save with review1/ci/ci_analyst
        payload = {"pull_requests": [1], "shas": ["abc123"], "open_slices": ["slice1"], "review1": ["review1-1", "review1-2"], "ci": ["ci-1"], "ci_analyst": ["analyst-1"], }
        saved = save(root, **payload)
        assert saved["review1"] == payload["review1"]
        assert saved["ci"] == payload["ci"]
        assert saved["ci_analyst"] == payload["ci_analyst"]

        # Load and verify
        loaded = load(root)
        assert loaded["review1"] == payload["review1"]
        assert loaded["ci"] == payload["ci"]
        assert loaded["ci_analyst"] == payload["ci_analyst"]

        # Test default (no review1/ci/ci_analyst)
        save(root, pull_requests=[], shas=[], open_slices=[])
        loaded = load(root)
        assert loaded["review1"] == []
        assert loaded["ci"] == []
        assert loaded["ci_analyst"] == []


def test_watch_pr_checks_emit_structured_failure() -> None:
    """Acceptance 3: watch_pr_checks emits structured full-scope failure event."""
    from scripts.agents.watch_pr_checks import STRUCTURED_FAILURE, classify_checks, main

    # When checks are red, the structured failure event should be emitted
    # Use CANCELLED state to get RED classification (without registration_grace)
    checks = [{"name": "ci", "state": "CANCELLED", "bucket": "fail"}]
    classification = classify_checks(checks)
    assert classification == ("RED",), f"Expected RED, got {classification}"

    # STRUCTURED_FAILURE should have the expected structure
    assert STRUCTURED_FAILURE["event"] == "full-scope-failure"
    assert STRUCTURED_FAILURE["spawned_agents"] is False


def test_guard_parts_mid_cycle_hook() -> None:
    """Acceptance 4: guard_parts/01.py mid-cycle guard hook if needed."""
    mod = importlib.import_module("harness.hooks.guard_parts.01")
    mid_cycle_guard = mod.mid_cycle_guard

    # When review1 or ci_analyst are active, guard should deny
    snapshot_with_review1 = {"review1": ["r1"], "ci_analyst": []}
    reason = mid_cycle_guard(snapshot_with_review1)
    assert "mid-cycle barrier active" in reason

    snapshot_active_ci = {"review1": [], "ci_analyst": ["ca1"]}
    reason = mid_cycle_guard(snapshot_active_ci)
    assert "mid-cycle barrier active" in reason

    # When neither is active, guard should allow
    snapshot_clear = {"review1": [], "ci_analyst": []}
    reason = mid_cycle_guard(snapshot_clear)
    assert reason == ""


def test_ci_cd_skill_within_budget() -> None:
    """Acceptance 5: ci-cd skill <= 3200 bytes (budget enforcement)."""
    skill_path = ROOT / "harness" / "skills" / "ci-cd" / "SKILL.md"
    size = skill_path.stat().st_size
    assert size <= 3200, f"ci-cd/SKILL.md is {size} bytes, exceeds 3200 ceiling"