"""Tests for #1019 Slice 1: static prompt & skill de-hobbling audit."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))

from runtime import brain_cli, context_rot  # noqa: E402


def test_audit_prompt_hobbles_detects_rules_and_skips_fences(tmp_path: Path) -> None:
    bad = tmp_path / "SKILL.md"
    bad.write_text(
        "<brainstorm>step by step</brainstorm>\n"
        + ("CRITICAL: IMPORTANT: YOU MUST ALWAYS BE EXTRA CAREFUL\n" * 6)
        + "Double-check your work after every edit.\n"
        + "## When to use\n"
        + ("example " * 700)
        + "\n",
        encoding="utf-8",
    )
    fenced = tmp_path / "CLEAN.md"
    fenced.write_text("```md\n<brainstorm>negative example</brainstorm>\n```\n", encoding="utf-8")
    res = context_rot.audit_prompt_hobbles([bad, fenced], strict_ci=True)
    assert not res["ok"] and res["errorCount"] == 2
    rules = {item["rule"] for item in res["findings"]}
    assert {
        "explicit-reasoning-scaffold",
        "uncalibrated-effort-booster",
        "mid-loop-verification-ritual",
        "oversized-trigger-prose",
    }.issubset(rules)
    assert all(item["path"] != fenced.as_posix() for item in res["findings"])


def test_doctor_prompt_audit_cli_clean_on_repo(capsys) -> None:
    rc = brain_cli.doctor_command(
        ROOT / "harness",
        ["--prompt-audit", "--json"],
        lambda _r, a: (ROOT, a),
        lambda p: p,
        lambda r, n: r / "runtime" / n,
        lambda _n, _p: context_rot,
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0 and payload["ok"] is True and payload["errorCount"] == 0
