"""Issue 645: a failing test flags investigation and does not rewrite agreed behavior."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import references_root  # noqa: E402

INVESTIGATION = (
    "A failing test flags an area for investigation. It does not change desired, "
    "agreed product behavior. If the failure is the desirable behavior showing up, "
    "fix or change the test — never strip agreed product behavior so an older assertion goes green."
)
COMPANIONS = ("caveman=ultra", "ponytail=ultra", "radio silence", "Memory", "MemPalace", "Graphify", )

def test_investigation_rule_and_companion_defaults() -> None:
    design = (references_root(ROOT) / "test-design.md").read_text(encoding="utf-8")
    cycle = (references_root(ROOT) / "delivery-cycle.md").read_text(encoding="utf-8")
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert design.count(INVESTIGATION) == 1
    assert "## Investigation" in design
    assert "Equivalence partitioning" in design
    assert "Thin-router content pin" in design
    assert len(design.splitlines()) < 80
    assert "test-design.md#investigation" in cycle
    for token in COMPANIONS:
        assert token in agents
