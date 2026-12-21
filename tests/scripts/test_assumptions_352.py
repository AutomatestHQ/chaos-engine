"""Assumption rows on the handoff resume text (#352)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402
sys.path.insert(0, str(runtime_root(ROOT)))

import handoff_receipt  # noqa: E402

def test_three_tagged_assumptions_are_in_the_first_ten_lines():
    receipt = {
        "headSha": "abc123def456",
        "open": {"next": "ship"},
        "coverage": "unknown",
        "outcome": "unknown",
        "rows": [{"tag": "note", "text": "ignore-me"}, {"tag": "assumption", "text": "alpha-holds"}, {"tag": "assumption", "text": "beta-holds"}, {"tag": "assumption", "text": "gamma-holds"}, ],
    }
    lines = handoff_receipt.resume_from_receipt(receipt).splitlines()
    head = lines[:10]
    assert len(lines) <= 10 or all(item in "\n".join(head) for item in ("alpha-holds", "beta-holds", "gamma-holds"))
    joined = "\n".join(head)
    assert "alpha-holds" in joined
    assert "beta-holds" in joined
    assert "gamma-holds" in joined
    assert "ignore-me" not in joined

def test_no_assumptions_prints_none():
    text = handoff_receipt.resume_from_receipt({"headSha": "abc123def456", "open": {"next": "ship"}})
    assert "assumptions: none" in text.splitlines()
