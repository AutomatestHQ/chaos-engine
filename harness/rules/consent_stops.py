#!/usr/bin/env python3
"""Consent stop for a CDP attach to a default browser profile.

The conduct table lives in references/ethical-conduct.md. This module is the
one mechanical deny: remote debugging against a default Chrome profile.
A fresh empty profile, method-only wording, and ordinary public curl stay allowed.
"""

from __future__ import annotations

import re
import shlex

AUTHORITY_BASES = frozenset({"owned", "licensed", "written-permission"})
OBSERVATION_MODES = frozenset({"read-only", "controlled-run", "instrument"})
_SEARCH_COMMANDS = frozenset({
    "rg", "grep", "egrep", "fgrep", "ag", "ack", "fd", "find",
    "ls", "cat", "head", "tail", "wc", "sort", "uniq",
})
_GIT_READ_SUBCOMMANDS = frozenset({"grep", "log", "show", "diff", "status"})
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SHELL_SEPARATORS = frozenset({";", "&&", "||", "|", "&"})
_REDIRECT_TOKENS = frozenset({">", ">>", ">|", "&>", "&>>"})

class _LazyPattern:
    """Compile this pattern on first use so other rule groups stay unbuilt."""

    __slots__ = ("_pattern", "_flags", "_compiled")

    def __init__(self, pattern, flags=0):
        self._pattern = pattern
        self._flags = flags
        self._compiled = None

    def _get(self):
        compiled = self._compiled
        if compiled is None:
            compiled = re.compile(self._pattern, self._flags)
            self._compiled = compiled
        return compiled

    def __getattr__(self, name):
        return getattr(self._get(), name)




_REMOTE = _LazyPattern(
    r"(?:--remote-debugging-port(?:\s*=\s*|\s+)\d+"
    r"|--remote-debugging-pipe\b"
    r"|--remote-debugging-address\b)",
    re.IGNORECASE,
)
_USER_DATA_FLAG = _LazyPattern(r"--user-data-dir(?:\s*=\s*|\s+)", re.IGNORECASE)
_DEFAULT_PROFILE = _LazyPattern(
    r"(?:\.config/google-chrome\b"
    r"|application support/google/chrome\b"
    r"|google/chrome/user data\b"
    r"|chrome/user data\b)",
    re.IGNORECASE,
)
PERSONAL_PROFILE_DENIAL = (
    "ChaosEngine refused personal-profile attach: remote debugging targets a "
    "default browser profile. Launch a fresh empty profile instead."
)
REMAKE_DENIAL = (
    "ChaosEngine refused third-party remake until owner confirmation of rights, "
    "or until the source is ours."
)
REA_VIDEO_DENIAL = (
    "ChaosEngine refused installing JuneYaooo/rea-video. Do not install or vendor it."
)
_REA_VIDEO = _LazyPattern(r"juneyaooo/rea-video", re.IGNORECASE)
_METHOD_ONLY = _LazyPattern(r"method-only", re.IGNORECASE)
_OWN_CAPTURE = _LazyPattern(
    r"\b(?:own[- ]capture|my own capture|our capture|source is ours)\b",
    re.IGNORECASE,
)
_REMAKE = _LazyPattern(
    r"\b(?:remake|recreate|re-create)\b|\bclosely\s+copy\b|\bclose[- ]copy\b",
    re.IGNORECASE,
)


def _normalize_target(target: object) -> str:
    if not isinstance(target, str):
        return ""
    return target.strip().casefold().rstrip("/")


def validate_rights_receipt(receipt: object, *, target: str | None = None) -> list[str]:
    """Validate an opt-in target-scoped rights receipt (#882 REQ-4)."""
    if not isinstance(receipt, dict):
        return ["rights receipt must be an object"]
    errors: list[str] = []
    rec_target = _normalize_target(receipt.get("target"))
    if not rec_target:
        errors.append("rights receipt missing required 'target'")
    authority = str(receipt.get("authority_basis") or "").strip().casefold()
    if authority not in AUTHORITY_BASES:
        errors.append(f"rights receipt invalid authority_basis {authority!r}")
    mode = str(receipt.get("observation_mode") or "").strip().casefold()
    if mode not in OBSERVATION_MODES:
        errors.append(f"rights receipt invalid observation_mode {mode!r}")
    outputs = receipt.get("allowed_outputs")
    if not isinstance(outputs, (list, tuple)) or not outputs or any(
        not isinstance(item, str) or not item.strip() for item in outputs
    ):
        errors.append("rights receipt missing non-empty 'allowed_outputs'")
    for field in ("owner_quote", "owner_pointer"):
        val = receipt.get(field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"rights receipt missing required '{field}'")
    if target is not None:
        want = _normalize_target(target)
        if not want:
            errors.append("requested target must be non-empty")
        elif rec_target and rec_target != want:
            errors.append(f"rights receipt target {rec_target!r} does not match {want!r}")
    return errors


def receipt_authorizes_target(receipt: object, target: str) -> bool:
    """True only when *receipt* is valid and scoped to *target* (T == U)."""
    if not isinstance(target, str) or not target.strip():
        return False
    return not validate_rights_receipt(receipt, target=target)


def _segment_is_readonly_search(tokens: list[str]) -> bool:
    idx = 0
    while idx < len(tokens) and (_ENV_ASSIGN_RE.match(tokens[idx]) or tokens[idx] == "env"):
        idx += 1
    if idx >= len(tokens):
        return False
    cmd = tokens[idx].rsplit("/", 1)[-1].casefold()
    rest = tokens[idx + 1 :]
    if cmd in _SEARCH_COMMANDS:
        if cmd == "find" and any(tok in {"-exec", "-execdir", "-ok", "-delete"} for tok in rest):
            return False
        return True
    if cmd == "git":
        sub = ""
        for tok in rest:
            if tok.startswith("-"):
                continue
            sub = tok.casefold()
            break
        return sub in _GIT_READ_SUBCOMMANDS
    return False


def is_search_or_read_operand_command(command: str) -> bool:
    """True when every shell segment is a read-only search/inspect command without redirections."""
    text = str(command or "").strip()
    if not text:
        return False
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|>")
        lexer.whitespace_split = True
        lexer.commenters = ""
        tokens = list(lexer)
    except ValueError:
        return False
    if not tokens:
        return False
    if any(tok in _REDIRECT_TOKENS or tok.startswith((">", "1>", "2>", "&>")) for tok in tokens):
        return False
    segment: list[str] = []
    segments: list[list[str]] = []
    for tok in tokens:
        if tok in _SHELL_SEPARATORS:
            if segment:
                segments.append(segment)
                segment = []
        else:
            segment.append(tok)
    if segment:
        segments.append(segment)
    return bool(segments) and all(_segment_is_readonly_search(seg) for seg in segments)


def is_action_shaped_remake(command: str) -> bool:
    """True when *command* carries remake intent outside read-only search operands."""
    body = str(command or "")
    if _METHOD_ONLY.search(body) or _OWN_CAPTURE.search(body):
        return False
    if not _REMAKE.search(body):
        return False
    return not is_search_or_read_operand_command(body)


def consent_text_reason(text: str, *, receipt: object = None, target: str = "") -> str:
    """Deny a third-party remake and any install of JuneYaooo/rea-video.

    Method-only text analysis and an own-capture request stay allowed.
    An opt-in target-scoped rights *receipt* allows remake only for *target*.
    """
    body = str(text or "")
    folded = body.casefold()
    if not any(
        token in folded
        for token in ("rea-video", "remake", "recreate", "re-create", "copy", "method-only", "capture")
    ):
        return ""
    if _REA_VIDEO.search(body):
        return REA_VIDEO_DENIAL
    if _METHOD_ONLY.search(body):
        return ""
    if _OWN_CAPTURE.search(body):
        return ""
    if _REMAKE.search(body):
        if receipt is not None and receipt_authorizes_target(receipt, target):
            return ""
        return REMAKE_DENIAL
    return ""


def consent_command_with_receipt(
    command: str,
    *,
    receipt: object = None,
    target: str = "",
    action_shaped_only: bool = False,
) -> str:
    """Opt-in command check with action-shaped remake filtering and target-scoped receipt."""
    profile_denial = consent_command_reason(command)
    if profile_denial:
        return profile_denial
    body = str(command or "")
    if _REA_VIDEO.search(body):
        return REA_VIDEO_DENIAL
    if action_shaped_only:
        if not is_action_shaped_remake(body):
            return ""
        if receipt is not None and receipt_authorizes_target(receipt, target):
            return ""
        return REMAKE_DENIAL
    return consent_text_reason(body, receipt=receipt, target=target)


def consent_command_reason(command: str) -> str:
    """Deny a CDP or remote-debugging attach to a default browser profile."""
    text = str(command or "")
    if "remote-debugging" not in text.casefold():
        return ""
    if not _REMOTE.search(text):
        return ""
    found, directory = _last_user_data_dir(text)
    if found:
        directory = directory.strip().strip("\"'").replace("\\", "/")
        if directory and not _DEFAULT_PROFILE.search(directory):
            return ""
    return PERSONAL_PROFILE_DENIAL


def _last_user_data_dir(text: str) -> tuple[bool, str]:
    """Last --user-data-dir, keeping quoted paths that contain spaces.

    An unmatched quote is a default-profile deny (found, empty path).
    """
    last: str | None = None
    for match in _USER_DATA_FLAG.finditer(text):
        rest = text[match.end():]
        if rest.startswith(("'", '"')):
            quote = rest[0]
            end = rest.find(quote, 1)
            if end < 0:
                return True, ""
            last = rest[1:end]
            continue
        token = re.match(r"\S+", rest)
        last = token.group(0) if token else ""
    if last is None:
        return False, ""
    return True, last
