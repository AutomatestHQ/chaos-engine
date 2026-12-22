#!/usr/bin/env python3
"""Role-scoped fileRegex write sandbox & IDE/git RCE sink firewall (#1173)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

ROLE_WRITE_REGEX: dict[str, str | None] = {
    "reviewer": None,
    "auditor": None,
    "groomer": None,
    "backlog-groomer": None,
    "architect": r"^docs/.+\.mdx?$",
    "docs-writer": r"^(?:docs/.+\.mdx?|README\.md|CHANGELOG\.md)$",
    "coder": r"^.+$",
}

IDE_GIT_SINK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\.vscode/(?:settings|tasks|launch|mcp)\.json$"),
    re.compile(r"^\.vscode/.*"),
    re.compile(r"(?:^|/)[^/]+\.code-workspace$"),
    re.compile(r"^\.idea(?:/.*)?$"),
    re.compile(r"^\.git(?:/.*)?$"),
    re.compile(r"^\.grok(?:/.*)?$"),
    re.compile(r"^\.github/workflows/.*"),
)

_DIFF_HEADER_RE = re.compile(r"^(?:---|\+\+\+)\s+(?P<path>.+)$")
_DIFF_GIT_RE = re.compile(r"^diff --git\s+a/(?P<a>.+?)\s+b/(?P<b>.+)$")
_RENAME_TO_RE = re.compile(r"^(?:rename|copy)\s+to\s+(?P<path>.+)$")


@dataclass(frozen=True)
class BatchApprovalLease:
    """Upfront owner lease unlocking specific IDE/git sink paths."""

    lease_id: str
    approved_sinks: frozenset[str] = frozenset()
    allow_sink_patterns: tuple[str, ...] = ()
    active: bool = True

    def allows(self, rel_posix: str) -> bool:
        if not self.active or not self.lease_id.strip():
            return False
        return rel_posix in self.approved_sinks or any(
            re.fullmatch(pat, rel_posix) for pat in self.allow_sink_patterns
        )

@dataclass(frozen=True)
class SandboxDecision:
    allowed: bool
    role: str
    reason: str
    paths: tuple[str, ...] = ()
    denied: tuple[dict[str, str], ...] = ()

def _clean_diff_token(raw: str) -> str:
    token = raw.split("\t", 1)[0].strip()
    if len(token) >= 2 and token[0] == '"' and token[-1] == '"':
        token = token[1:-1]
    return token.replace("\\", "/")

def extract_patch_paths(patch_text: str) -> list[str]:
    """Extract target repo-relative paths from a unified diff fail-closed."""
    paths: list[str] = []
    pending_old: str | None = None
    for line in patch_text.splitlines():
        if m_git := _DIFF_GIT_RE.match(line):
            if b_path := _clean_diff_token(m_git.group("b")):
                paths.append(b_path)
            pending_old = None
        elif m_ren := _RENAME_TO_RE.match(line):
            paths.append(_clean_diff_token(m_ren.group("path")))
        elif _DIFF_HEADER_RE.match(line):
            token = _clean_diff_token(line[4:])
            if line.startswith("--- "):
                pending_old = token[2:] if token.startswith("a/") else token
            else:
                if token != "/dev/null":
                    paths.append(token[2:] if token.startswith("b/") else token)
                elif pending_old and pending_old != "/dev/null":
                    paths.append(pending_old)
                pending_old = None
    return list(dict.fromkeys(p for p in paths if p))

def _canonical_relpath(raw_path: str | Path, repo_root: Path) -> tuple[str | None, str | None]:
    text = str(raw_path).replace("\\", "/").strip()
    if not text or "\x00" in text:
        return None, "INVALID_PATH"
    root_real = Path(os.path.realpath(repo_root))
    cand = text if os.path.isabs(text) else os.path.join(str(root_real), text)
    target_real = Path(os.path.realpath(cand))
    if target_real == root_real or not target_real.is_relative_to(root_real):
        return None, "OUTSIDE_REPO"
    return target_real.relative_to(root_real).as_posix(), None

def _is_sink(rel_posix: str) -> bool:
    return any(pat.search(rel_posix) for pat in IDE_GIT_SINK_PATTERNS)

def validate_write(
    role: str, path: str | Path, repo_root: str | Path, *,
    lease: BatchApprovalLease | None = None, custom_regex: str | None = None,
) -> SandboxDecision:
    return validate_paths(role, [path], repo_root, lease=lease, custom_regex=custom_regex)

def validate_patch(
    role: str, patch_text: str, repo_root: str | Path, *,
    lease: BatchApprovalLease | None = None, custom_regex: str | None = None,
) -> SandboxDecision:
    paths = extract_patch_paths(patch_text)
    if not paths:
        return SandboxDecision(False, role, "EMPTY_PATCH")
    return validate_paths(role, paths, repo_root, lease=lease, custom_regex=custom_regex)

def validate_paths(
    role: str, paths: list[str | Path] | tuple[str | Path, ...], repo_root: str | Path, *,
    lease: BatchApprovalLease | None = None, custom_regex: str | None = None,
) -> SandboxDecision:
    norm_role = role.strip().lower()
    if norm_role not in ROLE_WRITE_REGEX and custom_regex is None:
        return SandboxDecision(False, role, "UNKNOWN_ROLE")
    pattern = custom_regex if custom_regex is not None else ROLE_WRITE_REGEX[norm_role]
    compiled = re.compile(pattern) if pattern is not None else None
    root = Path(repo_root)
    canonical, denied = [], []
    for raw in paths:
        rel, err = _canonical_relpath(raw, root)
        if err or rel is None:
            denied.append({"path": str(raw), "reason": err or "INVALID_PATH"})
            continue
        canonical.append(rel)
        if _is_sink(rel) and not (lease is not None and lease.allows(rel)):
            denied.append({"path": rel, "reason": "SINK_DENIED"})
        elif compiled is None:
            denied.append({"path": rel, "reason": "READ_ONLY_ROLE"})
        elif not compiled.fullmatch(rel):
            denied.append({"path": rel, "reason": "REGEX_MISMATCH"})
    if denied:
        return SandboxDecision(False, norm_role, denied[0]["reason"], tuple(canonical), tuple(denied))
    return SandboxDecision(True, norm_role, "OK", tuple(canonical), ())
