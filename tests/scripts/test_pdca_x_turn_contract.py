"""Contract checks for the canonical X-turn PDCA macro-loop definition."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.repo_layout import manifest_path, references_root, skills_root  # noqa: E402


def _section(text: str, heading: str) -> str:
    _, marker, rest = text.partition(f"{heading}\n")
    assert marker, f"missing heading: {heading}"
    body, _, _ = rest.partition("\n## ")
    return body


def test_delivery_cycle_defines_x_turn_pdca_loop() -> None:
    cycle = (references_root(ROOT) / "delivery-cycle.md").read_text(encoding="utf-8")
    section = _section(cycle, "## X-turn PDCA loop")
    for required in (
        "1. **P (Plan):**",
        "2. **D+C (Do + Check):**",
        "3. **A (Act):**",
        "4. **Loop:**",
        "unlimited delegation to `implementer` subagents",
        "strictly disjoint file sets",
        "one single mega PR",
        "max 2 per PR",
        "never parallel",
        "never arm `gh pr merge --auto`",
        "gh pr merge --merge",
        "no strategy flag and no `-d`",
        "fast-forward primary checkout first",
        "Zero-noise convergence",
        "PDCA cap = 3",
        "Two-Strike replan",
        "capped at 2 sequential rounds",
        "closing keywords",
    ):
        assert required in section, f"missing in X-turn PDCA loop section: {required}"
    assert "Arm `gh pr merge --auto`" not in cycle


def test_x_turn_pdca_cross_references_and_glossary() -> None:
    checklist = (references_root(ROOT) / "design-review-video-checklist.md").read_text(encoding="utf-8")
    assert "delivery-cycle.md#x-turn-pdca-loop" in checklist
    assert "`Cap: 3`" in checklist

    skill = (skills_root(ROOT) / "chaos-engine" / "SKILL.md").read_text(encoding="utf-8")
    assert "delivery-cycle.md#x-turn-pdca-loop" in skill

    overview = (ROOT / "docs" / "guides" / "overview.md").read_text(encoding="utf-8")
    assert "../../harness/references/delivery-cycle.md#x-turn-pdca-loop" in overview

    keywords = json.loads((references_root(ROOT) / "keywords.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in keywords["keywords"]}
    assert "x-turn-pdca-loop" in by_id
    entry = by_id["x-turn-pdca-loop"]
    assert entry["phrases"] == ["X-turn PDCA loop", "consecutive PDCA turns"]
    assert entry["kind"] == "ritual"
    assert entry["scope"] == "status"
    assert entry["enforced_by"] == "prose"
    assert entry["prose_refs"] == ["references/delivery-cycle.md#x-turn-pdca-loop"]

    kw_doc = (ROOT / "docs" / "reference" / "keywords.md").read_text(encoding="utf-8")
    agent_doc = (ROOT / "docs" / "agents" / "reference.md").read_text(encoding="utf-8")
    assert "X-turn PDCA loop" in kw_doc
    assert "X-turn PDCA loop" in agent_doc


def test_bot_entry_and_always_loaded_budget_preserved() -> None:
    budget = json.loads(manifest_path(ROOT, "always-loaded-budget.json").read_text(encoding="utf-8"))
    assert budget["bytes"] == 7086
    bot_entry = (references_root(ROOT) / "bot-entry.md").read_text(encoding="utf-8")
    assert "X-turn PDCA loop" not in bot_entry
