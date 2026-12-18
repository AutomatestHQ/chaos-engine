#!/usr/bin/env python3
"""Shared retrospective AST parser & technical rule canonicalizer (#787)."""

from __future__ import annotations

import re
from typing import Any

SECTIONS = (
    "what_happened",
    "why_it_happened",
    "keep_doing",
    "stop_doing",
    "start_doing",
    "next_action",
    "enhancements",
)

_SECTION_ALIASES: dict[str, str] = {
    "what happened": "what_happened",
    "why it happened": "why_it_happened",
    "why": "why_it_happened",
    "prevention": "why_it_happened",
    "keep doing": "keep_doing",
    "keep": "keep_doing",
    "continue doing": "keep_doing",
    "continue": "keep_doing",
    "stop doing": "stop_doing",
    "stop": "stop_doing",
    "start doing": "start_doing",
    "start": "start_doing",
    "next action": "next_action",
    "enhancements": "enhancements",
}

_LABEL_PATTERN = "|".join(sorted((re.escape(k) for k in _SECTION_ALIASES), key=len, reverse=True))
_HEADING_OR_INLINE = re.compile(
    rf"^[ \t]*(?:#{{1,6}}[ \t]+)?(?:[-*+][ \t]+)?(?:\*\*|`)?"
    rf"(?P<label>{_LABEL_PATTERN})"
    rf"(?:\*\*|`)?[ \t]*(?P<colon>:)?(?:\*\*)?[ \t]*(?P<rest>.*)$",
    re.IGNORECASE,
)
_GENERIC_HEADING = re.compile(r"^[ \t]*#{1,6}[ \t]+(?P<title>.+?)\s*$")
_BULLET_PREFIX = re.compile(r"^(?:[-*+]|\d+[.)])\s+(?P<body>.*)$")

_SECRET_RE = re.compile(
    r"(?i)(?:bearer\s+\S+|(?:gh[oprsu]_|github_pat_|sk-|xox[baprs]-)[A-Za-z0-9_.\-]+|"
    r"(?:api[_-]?key|password|secret|access[_-]?token|token|credential)\s*[:=]\s*\S+)"
)
_HOME_PATH_RE = re.compile(r"(?:[A-Za-z]:\\Users\\[^\\/\s\"']+|/(?:home|Users)/[^/\s\"']+)")
_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_DUMP_MARKER_RE = re.compile(r"(?i)\b(?:raw\s+system\s+prompt|system\s+prompt\s+dump|full\s+transcript)\b")

_SURFACE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "hooks": ("hook", "pretooluse", "posttooluse", "stop hook", "guard", "lifecycle", "sessionstart"),
    "cli": ("tool.py", "cli", "subcommand", "exit code", "stderr", "stdout", "--json"),
    "skills": ("skill.md", "skill", "l1", "l2", "references/", "budget"),
    "hosts": ("claude", "codex", "gemini", "grok", "copilot", "opencode", "cursor", "antigravity", "openbot"),
    "tui": ("tui", "render", "ansi", "tty", "columns", "plan watch", "ce_ui"),
    "verification": ("test", "pytest", "unittest", "pre-done", "verify", "check", "ci"),
    "stores": ("mempalace", "graphify", "memory", "retrieve", "retro", "heuristics"),
    "installer": ("install.py", "bootstrap", "doctor", "repair", "overlay"),
}

_SURFACE_PATTERNS: dict[str, re.Pattern[str]] = {
    "hooks": re.compile(r"\b(?:hooks?|pretooluse|posttooluse|stop\s+hooks?|guards?|lifecycle|sessionstart)\b"),
    "cli": re.compile(r"(?:\b(?:tool\.py|cli|subcommands?|exit\s+codes?|stderr|stdout)\b|(?<![A-Za-z0-9_-])--json(?![A-Za-z0-9_-]))"),
    "skills": re.compile(r"(?:\b(?:skill\.md|skills?|l1|l2|budgets?)\b|(?<![A-Za-z0-9_])references/)"),
    "hosts": re.compile(r"\b(?:claude|codex|gemini|grok|copilot|opencode|cursor|antigravity|openbot)\b"),
    "tui": re.compile(r"\b(?:tui|renders?|rendering|ansi|tty|columns?|plan\s+watch|ce_ui)\b"),
    "verification": re.compile(r"\b(?:tests?|testing|tested|pytest|unittest|pre-done|verif(?:y|ying|ied|ication)|checks?|checking|ci)\b"),
    "stores": re.compile(r"\b(?:mempalace|graphify|memor(?:y|ies)|retriev(?:e|al|ing)|retros?|retrospectives?|heuristics?)\b"),
    "installer": re.compile(r"\b(?:install\.py|bootstrap|doctor|repair|overlays?)\b"),
}

_DOUBLE_LOOP_MARKERS = (
    "premise",
    "policy",
    "contract",
    "gate",
    "budget",
    "threshold",
    "parser",
    "schema",
    "validator",
    "spec",
    "missing check",
    "structural",
    "assumption",
    "architecture",
    "blind spot",
)

_DOUBLE_LOOP_RE = re.compile(
    r"\b(?:premises?|polic(?:y|ies)|contracts?|gates?|budgets?|thresholds?|parsers?|"
    r"schemas?|validators?|specs?|missing\s+checks?|structural|assumptions?|architecture|blind\s+spots?)\b"
)


def sanitize_technical_rule(text: str, *, max_len: int = 240) -> str:
    """Canonicalize a technical lesson while keeping backticked code/flags intact (#787 BUG-08)."""
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        raise ValueError("empty technical rule")
    if _DUMP_MARKER_RE.search(cleaned):
        raise ValueError("transcript or prompt dump rejected")
    cleaned = _SECRET_RE.sub("[redacted]", cleaned)
    cleaned = _HOME_PATH_RE.sub("<home>", cleaned)
    cleaned = _EMAIL_RE.sub("<email>", cleaned)
    cleaned = cleaned.strip()
    if not cleaned:
        raise ValueError("empty technical rule after sanitization")
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def classify_loop_depth(why_items: list[str], full_text: str = "") -> str:
    """Distinguish single-loop tactical slips from double-loop premise flaws (#787 P4)."""
    blob = (" ".join(why_items) + " " + full_text).casefold()
    if _DOUBLE_LOOP_RE.search(blob):
        return "double-loop"
    return "single-loop"


def classify_portability(text: str, *, loop_depth: str = "single-loop") -> tuple[str, list[str]]:
    """Classify scope (`upstream-harness`, `user-global`, `workspace-local`) and surface tags (#787 P8)."""
    low = str(text or "").casefold()
    surfaces = [
        name
        for name, pattern in _SURFACE_PATTERNS.items()
        if pattern.search(low)
    ]
    if not surfaces:
        surfaces = ["workflow"]
    harness_hits = sum(1 for s in surfaces if s in {"hooks", "cli", "skills", "hosts", "tui", "stores", "installer"})
    if harness_hits >= 1 or (loop_depth == "double-loop" and "verification" in surfaces):
        return "upstream-harness", surfaces
    if "verification" in surfaces or "workflow" in surfaces:
        return "user-global", surfaces
    return "workspace-local", surfaces


def _strip_bullet(line: str) -> str:
    m = _BULLET_PREFIX.match(line.strip())
    return m.group("body").strip() if m else line.strip()


def _parse_enhancements(lines: list[str]) -> tuple[list[dict[str, str]], list[str]]:
    enhancements: list[dict[str, str]] = []
    awaiting: list[str] = []
    url_re = re.compile(r"https://github\.com/\S+", re.IGNORECASE)
    disp_re = re.compile(
        r"^(?:`?(shipped|tracked|rejected|awaiting approval|awaiting confirmation)`?\s*:\s*|\*\*(shipped|tracked|rejected|awaiting approval|awaiting confirmation)\s*:?\*\*\s*:?\s*)(.+)$",
        re.IGNORECASE,
    )
    for raw in lines:
        body = _strip_bullet(raw)
        if not body:
            continue
        m = disp_re.match(body)
        if not m:
            continue
        kind = (m.group(1) or m.group(2) or "").lower()
        rest = m.group(3).strip()
        urls = url_re.findall(rest)
        enhancements.append({"kind": kind, "text": rest, "url": urls[0] if urls else ""})
        if kind in {"awaiting approval", "awaiting confirmation"} and rest:
            awaiting.append(rest)
    return enhancements, awaiting


def parse_retrospective(message: str) -> dict[str, Any]:
    """Parse structured or inline retrospective sections into normalized AST (#787 BUG-03/04)."""
    sections: dict[str, list[str]] = {name: [] for name in SECTIONS}
    current: str | None = None
    in_code_fence = False

    for raw in (message or "").splitlines():
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_code_fence = not in_code_fence
            continue
        if in_code_fence or not stripped:
            continue

        is_markdown_heading = stripped.startswith("#")
        matched = _HEADING_OR_INLINE.match(raw)
        if matched is not None:
            label = re.sub(r"\s+", " ", matched.group("label").strip().casefold())
            colon = bool(matched.group("colon"))
            rest = matched.group("rest").strip()
            # Only treat as a section boundary when it has a colon, is a markdown heading,
            # or matches an exact standalone multi-word heading with no trailing prose.
            is_multiword = " " in label
            if colon or is_markdown_heading or (is_multiword and not rest):
                sec = _SECTION_ALIASES.get(label)
                if sec is not None:
                    current = sec
                    if rest:
                        item = _strip_bullet(rest)
                        if item:
                            sections[current].append(item)
                    continue

        if is_markdown_heading:
            g = _GENERIC_HEADING.match(raw)
            if g is not None:
                title = g.group("title").strip().casefold()
                if title in _SECTION_ALIASES:
                    current = _SECTION_ALIASES[title]
                elif title.startswith("evidence pack") and current == "enhancements":
                    pass
                else:
                    current = None
                continue

        if current is not None:
            if current == "enhancements":
                sections[current].append(stripped)
            else:
                item = _strip_bullet(stripped)
                if item:
                    sections[current].append(item)

    enhancements, awaiting = _parse_enhancements(sections["enhancements"])
    loop_depth = classify_loop_depth(sections["why_it_happened"], message or "")
    rules: list[dict[str, Any]] = []
    polarity_map = {"keep_doing": "KEEP", "stop_doing": "STOP", "start_doing": "START"}
    for sec, pol in polarity_map.items():
        for raw_item in sections[sec]:
            try:
                canon = sanitize_technical_rule(raw_item)
            except ValueError:
                continue
            portability, surfaces = classify_portability(canon, loop_depth=loop_depth)
            rules.append(
                {
                    "section": sec,
                    "polarity": pol,
                    "text": raw_item,
                    "canonical_text": canon,
                    "loop_depth": loop_depth,
                    "portability_class": portability,
                    "surfaces": surfaces,
                }
            )

    required_core = ("what_happened", "why_it_happened", "keep_doing", "stop_doing", "start_doing", "next_action")
    valid_sections = all(bool(sections[k]) for k in required_core)
    return {
        "sections": sections,
        "valid_sections": valid_sections,
        "loop_depth": loop_depth,
        "rules": rules,
        "enhancements": enhancements,
        "awaiting_approval": awaiting,
    }
