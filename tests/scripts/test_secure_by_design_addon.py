"""Tests for the opt-in secure-by-design add-on (#810)."""

from __future__ import annotations

import re
from pathlib import Path

from harness.runtime import addon_catalog, harness_index

REPO_ROOT = Path(__file__).resolve().parents[2]
ADDON_ROOT = REPO_ROOT / "addons" / "secure-by-design"
EXPECTED_SKILLS = (
    "zero-trust-mtls-pairing",
    "sealed-release-cicd",
    "mobile-resilience-and-anr-proofing",
    "agentic-cli-turn-detection",
    "mobile-terminal-ux-patterns",
    "apk-delivery",
    "mcp-tool-server-hardening",
    "e2e-security-gate",
)
PII_PATTERNS = (
    re.compile(r"/Users/|/home/|C:\\\\Users", re.IGNORECASE),
    re.compile(r"localhost|127\.0\.0\.1|192\.168\.|10\.\d+\.\d+\.\d+"),
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
)


def test_secure_by_design_addon_discovered_and_opt_in() -> None:
    found = addon_catalog.discover(REPO_ROOT)
    assert "secure-by-design" in found
    entry = found["secure-by-design"]
    assert entry["internal"] is True
    assert entry["root"] == ADDON_ROOT.resolve()
    manifest = entry["manifest"]
    assert manifest["router"] == "SKILL.md"
    assert (ADDON_ROOT / "SKILL.md").is_file()


def test_secure_by_design_skills_reachable_and_sanitized() -> None:
    router_text = (ADDON_ROOT / "SKILL.md").read_text(encoding="utf-8")
    for name in EXPECTED_SKILLS:
        skill_path = ADDON_ROOT / "skills" / name / "SKILL.md"
        assert skill_path.is_file(), f"missing skill: {skill_path}"
        assert f"skills/{name}/SKILL.md" in router_text
    assert harness_index.verify_skill_entrypoints_and_links(REPO_ROOT) == []

    for path in sorted(ADDON_ROOT.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        for pattern in PII_PATTERNS:
            assert not pattern.search(text), f"PII/local pattern {pattern.pattern} in {path}"
