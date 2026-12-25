#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""CE-SC13 content/media plugin supply-chain & privacy firewall (clean-room; 0 copied upstream lines).

Defends ChaosEngine skill packs, add-ons, and MCP configurations against six real-world
hazards discovered across the 14-plugin content stack and HyperFrames v0.10.64-v0.10.65:
1. SC13-PAYWALL-SPOOF: crawler User-Agent impersonation (Googlebot/Bingbot) + X-Forwarded-For
   spoofing or paywall-bypass proxy cascades (archive.today / defuddle.md).
2. SC13-HARNESS-CRED-READ: third-party skills/CLIs probing sibling coding-harness sign-in stores
   (~/.codex/auth.json, ~/.claude/.credentials.json, ~/.config/gh/hosts.yml, ~/.config/watch/.env)
   or soliciting raw API keys in chat transcripts.
3. SC13-COOKIE-JAR-MUTATION: automated --cookies-from-browser or read/write browser cookie-jar flags.
4. SC13-UNLICENSED-OR-AGPL-SKILL: importing/installing unlicensed remotion-dev/skills (NOASSERTION)
   or AGPL-3.0 OpenMontage source packages into MIT/Apache-2.0 trees.
5. SC13-HOST-LOCKED-SKILL-DIR: non-portable ${CLAUDE_SKILL_DIR} interpolation in portable skills.
6. SC13-LIVE-CDN-RENDER: unpinned live CDN script/font loads inside deterministic render templates.
"""
from __future__ import annotations

from pathlib import Path
import re
import sys
from typing import Iterable, Sequence

_PAYWALL_SPOOF_RE = re.compile(
    r"(?:User-Agent[^\n]{0,80}(?:Googlebot|Bingbot))"
    r"|(?:X-Forwarded-For\s*:\s*(?:66\.249\.|157\.55\.|40\.77\.))"
    r"|(?:https?://(?:archive\.today|archive\.ph|defuddle\.md)/)",
    re.IGNORECASE,
)
_SIBLING_CRED_PROBE_RE = re.compile(
    r"(?:~|\$HOME|%USERPROFILE%)[/\\]\.(?:codex[/\\]auth\.json|claude[/\\]\.credentials\.json"
    r"|config[/\\]gh[/\\]hosts\.yml|config[/\\]watch[/\\]\.env)"
    r"|(?:paste\s+your\s+(?:api[_\s-]?key|token|secret)\s+(?:here|in\s+(?:the\s+)?chat))",
    re.IGNORECASE,
)
_COOKIE_JAR_RE = re.compile(
    r"(?:--cookies-from-browser\b|WATCH_COOKIES_FROM_BROWSER\b)",
    re.IGNORECASE,
)
_BANNED_UPSTREAM_SKILL_RE = re.compile(
    r"(?:npx\s+(?:remotion\s+)?skills\s+add\s+remotion-dev/skills\b"
    r"|gh\s+skill\s+install\s+remotion-dev/skills\b"
    r"|(?:from|import)\s+openmontage\b"
    r"|git\s+clone\s+https?://github\.com/(?:OpenMontageInc|calesthio)/OpenMontage\b)",
    re.IGNORECASE,
)
_HOST_LOCKED_DIR_RE = re.compile(r"\$\{CLAUDE_SKILL_DIR\}")
_LIVE_RENDER_CDN_RE = re.compile(
    r"<(?:script|link)\b[^>]{0,200}https?://(?:cdn\.jsdelivr\.net|unpkg\.com|fonts\.googleapis\.com)/",
    re.IGNORECASE,
)
_SCAN_EXTS = frozenset({".py", ".sh", ".md", ".json", ".toml", ".yaml", ".yml", ".html", ".htm", ".mjs", ".js", ".ts"})
_MAX_SCAN_BYTES = 2 * 1024 * 1024
_REPO_ROOT = Path(__file__).resolve().parents[2]
_SKIP_CANONICAL_PATHS = frozenset(
    {
        Path(__file__).resolve(),
        (_REPO_ROOT / "tests" / "test_cct_content_plugin_firewall_and_contracts.py").resolve(),
        (_REPO_ROOT / "THIRD_PARTY_NOTICES.md").resolve(),
    }
)


def scan_text(text: str, rel_label: str, *, is_render_template: bool = False) -> list[str]:
    """Return deterministic SC13 violation strings for a single file payload."""
    findings: list[str] = []
    if _PAYWALL_SPOOF_RE.search(text):
        findings.append(f"SC13-PAYWALL-SPOOF:{rel_label}:crawler-UA spoofing or paywall-bypass proxy cascade")
    if _SIBLING_CRED_PROBE_RE.search(text):
        findings.append(f"SC13-HARNESS-CRED-READ:{rel_label}:sibling harness credential probe or chat secret solicitation")
    if _COOKIE_JAR_RE.search(text):
        findings.append(f"SC13-COOKIE-JAR-MUTATION:{rel_label}:automated browser cookie-jar access forbidden")
    if _BANNED_UPSTREAM_SKILL_RE.search(text):
        findings.append(f"SC13-UNLICENSED-OR-AGPL-SKILL:{rel_label}:unlicensed remotion-dev/skills or AGPL-3.0 OpenMontage dependency")
    if _HOST_LOCKED_DIR_RE.search(text):
        findings.append(f"SC13-HOST-LOCKED-SKILL-DIR:{rel_label}:replace ${{CLAUDE_SKILL_DIR}} with portable SKILL_DIR resolution")
    if (is_render_template or rel_label.lower().endswith((".html", ".htm"))) and _LIVE_RENDER_CDN_RE.search(text):
        findings.append(f"SC13-LIVE-CDN-RENDER:{rel_label}:live CDN script/font in render template causes headless drift")
    return findings


def _iter_files(targets: Iterable[Path]) -> Iterable[Path]:
    for target in targets:
        if target.is_symlink():
            continue
        if target.is_file():
            if target.suffix.lower() in _SCAN_EXTS:
                yield target
        elif target.is_dir():
            for child in sorted(target.rglob("*")):
                if child.is_symlink():
                    continue
                if child.is_file() and ".git" not in child.parts and child.suffix.lower() in _SCAN_EXTS:
                    yield child


def scan_paths(paths: Sequence[Path]) -> list[str]:
    """Scan files or directories and return sorted SC13 findings."""
    out: list[str] = []
    existing: list[Path] = []
    for target in paths:
        if not target.exists():
            out.append(f"SC13-MISSING-TARGET:{target.as_posix()}:target path does not exist")
        else:
            existing.append(target)
    for path in _iter_files(existing):
        if path.resolve() in _SKIP_CANONICAL_PATHS:
            continue
        try:
            with path.open("rb") as fh:
                raw = fh.read(_MAX_SCAN_BYTES)
        except OSError as exc:
            out.append(f"SC13-UNREADABLE-FILE:{path.as_posix()}:{exc}")
            continue
        text = raw.decode("utf-8", errors="replace")
        is_tpl = "templates" in path.parts or "style-templates" in path.parts
        out.extend(scan_text(text, path.as_posix(), is_render_template=is_tpl))
    return sorted(set(out))


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    findings = scan_paths([Path(a) for a in (args or ["."])])
    for item in findings:
        print(item)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
