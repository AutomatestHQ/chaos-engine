#!/usr/bin/env python3
"""Consent stops: default-profile CDP attach, third-party remake (with rights-receipt/v1), and rea-video.

The conduct table lives in references/ethical-conduct.md. Shell remake checks
focus on action-shaped commands and target-scoped rights receipts while keeping
read-only search operands, fresh empty browser profiles, method-only wording,
and ordinary public curl allowed.
"""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

RIGHTS_RECEIPT_SCHEMA = "rights-receipt/v1"
RIGHTS_RECEIPT_STATE_FILES = (
    ".chaos-engine-state/rights-receipts.json",
    ".chaos-engine-state/rights-receipt.json",
)
AUTHORITY_BASES = frozenset({"owned", "licensed", "written-permission"})
OBSERVATION_MODES = frozenset({"read-only", "controlled-run", "instrument"})
_SEARCH_COMMANDS = frozenset({
    "rg", "grep", "egrep", "fgrep", "ag", "ack", "fd", "find",
    "ls", "cat", "head", "tail", "wc", "sort", "uniq",
})
_PATH_OR_FLAG_COMMANDS = frozenset({"ls", "cat", "head", "tail", "wc", "sort", "uniq"})
_GIT_READ_SUBCOMMANDS = frozenset({"grep", "log", "show", "diff", "status"})
_SAFE_READONLY_ENV_VARS = frozenset({
    "LANG", "LC_ALL", "LC_CTYPE", "LC_COLLATE", "NO_COLOR", "TERM", "FORCE_COLOR",
})
_RG_EXEC_FLAGS = frozenset({"--pre", "--hostname-bin"})
_AG_ACK_EXEC_FLAGS = frozenset({"--pager"})
_FD_EXEC_FLAGS = frozenset({"-x", "-X", "--exec", "--exec-batch"})
_FIND_UNSAFE_PRIMARIES = frozenset({
    "-exec", "-execdir", "-ok", "-okdir", "-delete",
    "-fprint", "-fprint0", "-fprintf", "-fls",
})
_FIND_SEARCH_PRIMARIES = frozenset({
    "-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename",
    "-regex", "-iregex", "-type", "-maxdepth", "-mindepth",
})
_SORT_WRITE_FLAGS = frozenset({"-o", "--output", "--compress-program"})
_GIT_VALUE_FLAGS = frozenset({"-C", "--git-dir", "--work-tree", "--namespace", "--super-prefix"})
_GIT_EXEC_FLAGS = frozenset({
    "-c", "--config-env", "--exec-path", "--ext-diff", "--upload-pack", "--receive-pack",
    "--output", "-O", "--open-files-in-pager", "--paginate", "-p",
})
_URL_RE = re.compile(r"(?:https?|ssh|file)://[^\s\"'<>`]+", re.IGNORECASE)
_HOST_PORT_RE = re.compile(
    r"(?<![A-Za-z0-9_@.-])([a-z0-9-]+(?:\.[a-z0-9-]+)+:\d{1,5}(?:/[^\s\"'<>`]*)?)",
    re.IGNORECASE,
)
_HOST_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_@.-])([a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?::\d{1,5})?/[^\s\"'<>`]*)",
    re.IGNORECASE,
)
_BARE_DOMAIN_RE = re.compile(
    r"(?<![A-Za-z0-9_@.-])("
    r"[a-z0-9-]+(?:\.[a-z0-9-]+)+\.[a-z]{2,}"
    r"|[a-z0-9-]+\.(?:com|org|net|io|dev|ai|app|co|edu|gov|test)"
    r")(?![A-Za-z0-9_./:-])",
    re.IGNORECASE,
)
_COMPOUND_TARGET_RE = re.compile(r"\b[a-z0-9]+(?:[-_/][a-z0-9]+)+\b")
_IGNORED_COMPOUND_WORDS = frozenset({"re-create", "close-copy", "own-capture", "method-only"})
_ENV_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=")
_SHELL_SEPARATORS = frozenset({";", "&&", "||", "|"})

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
    """Validate a target-scoped rights receipt (rights-receipt/v1, #882 REQ-4)."""
    if not isinstance(receipt, dict):
        return ["rights receipt must be an object"]
    errors: list[str] = []
    if "schema" in receipt:
        raw_schema = receipt.get("schema")
        schema = raw_schema.strip() if isinstance(raw_schema, str) else ""
        if schema != RIGHTS_RECEIPT_SCHEMA:
            errors.append(f"rights receipt invalid schema {raw_schema!r}")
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


def load_rights_receipts(project: object) -> list[dict[str, object]]:
    """Load valid rights-receipt/v1 entries from project or repo-root .chaos-engine-state/."""
    if not project:
        return []
    try:
        base = Path(str(project)).resolve()
    except OSError:
        return []
    if not base.is_dir():
        return []
    roots: list[Path] = []
    for candidate in (base, *base.parents):
        roots.append(candidate)
        if (candidate / ".git").exists():
            break
    raw_items: list[object] = []
    seen_files: set[Path] = set()
    for root in roots:
        for rel in RIGHTS_RECEIPT_STATE_FILES:
            path = root / rel
            try:
                if not path.is_file() or path.is_symlink():
                    continue
                resolved = path.resolve()
                if resolved in seen_files or not resolved.is_relative_to(root):
                    continue
                seen_files.add(resolved)
                data = json.loads(resolved.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                nested = data.get("receipts")
                if isinstance(nested, list):
                    raw_items.extend(nested)
                else:
                    raw_items.append(data)
            elif isinstance(data, list):
                raw_items.extend(data)
    return [item for item in raw_items if isinstance(item, dict) and not validate_rights_receipt(item)]


def _extract_command_url_targets(body: str) -> tuple[list[str], str]:
    urls: list[str] = []
    masked = body
    for pattern in (_URL_RE, _HOST_PORT_RE, _HOST_PATH_RE, _BARE_DOMAIN_RE):
        for match in pattern.finditer(masked):
            raw = match.group(0).rstrip(".,;:)]}'\"")
            norm = _normalize_target(raw)
            if norm and norm not in urls:
                urls.append(norm)
        masked = pattern.sub(" ", masked)
    return urls, masked


def _non_flag_compound_targets(masked_body: str) -> list[str]:
    try:
        tokens = shlex.split(masked_body, posix=True)
    except ValueError:
        tokens = masked_body.split()
    found: list[str] = []
    for idx, tok in enumerate(tokens):
        if idx == 0:
            continue
        scan_tok = tok.split("=", 1)[1] if tok.startswith("-") and "=" in tok else ("" if tok.startswith("-") else tok)
        if not scan_tok:
            continue
        for match in _COMPOUND_TARGET_RE.findall(scan_tok.casefold()):
            if match in _IGNORED_COMPOUND_WORDS:
                continue
            if match not in found:
                found.append(match)
    return found


def _specific_named_target(rec_target: str) -> bool:
    if any(ch in rec_target for ch in "-_/.:"):
        return len(rec_target) >= 4
    return len(rec_target) >= 6


def receipts_authorize_command(receipts: object, command: str, *, target: str = "") -> bool:
    """True when valid *receipts* authorize *target* and all targets named in *command*."""
    if isinstance(receipts, dict):
        items: list[dict[str, object]] = [receipts]
    elif isinstance(receipts, (list, tuple)):
        items = [item for item in receipts if isinstance(item, dict)]
    else:
        return False
    valid_items = [item for item in items if not validate_rights_receipt(item)]
    if not valid_items:
        return False
    body = str(command or "")
    urls, masked = _extract_command_url_targets(body)
    if urls and not all(any(receipt_authorizes_target(item, url) for item in valid_items) for url in urls):
        return False
    compound = _non_flag_compound_targets(masked)
    if isinstance(target, str) and target.strip():
        if not any(receipt_authorizes_target(item, target) for item in valid_items):
            return False
        if compound and not all(any(receipt_authorizes_target(item, cid) for item in valid_items) for cid in compound):
            # Allow explicit target when command prose contains no conflicting target identifiers.
            norm_target = _normalize_target(target)
            if any(cid != norm_target and cid not in norm_target for cid in compound):
                return False
        return True
    if compound:
        return all(any(receipt_authorizes_target(item, cid) for item in valid_items) for cid in compound)
    if urls:
        return True
    folded = masked.casefold()
    for item in valid_items:
        rec_target = _normalize_target(item.get("target"))
        if not _specific_named_target(rec_target):
            continue
        if re.search(rf"(?<![a-z0-9_.-]){re.escape(rec_target)}(?![a-z0-9_.-])", folded):
            return True
    return False


def _has_real_path_or_flag(rest: list[str]) -> bool:
    for tok in rest:
        if tok.startswith("-") and len(tok) >= 2:
            return True
        if tok in {".", ".."} or "/" in tok:
            return True
        if "." in tok and not tok.endswith(".") and not tok.startswith("."):
            return True
    return False


def _segment_is_readonly_search(tokens: list[str]) -> bool:
    idx = 0
    while idx < len(tokens):
        match = _ENV_ASSIGN_RE.match(tokens[idx])
        if match and match.group(1) in _SAFE_READONLY_ENV_VARS:
            idx += 1
            continue
        break
    if idx >= len(tokens):
        return False
    raw_cmd = tokens[idx].rsplit("/", 1)[-1]
    if raw_cmd != raw_cmd.lower():
        return False
    cmd = raw_cmd
    rest = tokens[idx + 1 :]
    if cmd in _SEARCH_COMMANDS:
        if cmd == "find":
            if any(tok in _FIND_UNSAFE_PRIMARIES for tok in rest):
                return False
            return any(tok in _FIND_SEARCH_PRIMARIES or tok in {".", ".."} or "/" in tok for tok in rest)
        if cmd == "fd" and any(
            tok in _FD_EXEC_FLAGS
            or tok.startswith(("--exec=", "--exec-batch=", "-x", "-X"))
            or (tok.startswith("-") and not tok.startswith("--") and ("x" in tok[1:] or "X" in tok[1:]))
            for tok in rest
        ):
            return False
        if cmd == "rg" and any(
            tok in _RG_EXEC_FLAGS or tok.startswith(("--pre=", "--hostname-bin="))
            for tok in rest
        ):
            return False
        if cmd in {"ag", "ack"} and any(
            tok in _AG_ACK_EXEC_FLAGS or tok.startswith("--pager=")
            for tok in rest
        ):
            return False
        if cmd == "sort" and any(
            tok in _SORT_WRITE_FLAGS
            or tok.startswith(("--output=", "--compress-program="))
            or (tok.startswith("-") and not tok.startswith("--") and "o" in tok[1:])
            for tok in rest
        ):
            return False
        if cmd in _PATH_OR_FLAG_COMMANDS and not _has_real_path_or_flag(rest):
            return False
        return True
    if cmd == "git":
        if any(
            tok in _GIT_EXEC_FLAGS
            or tok.startswith(("-c", "--config-env=", "--exec-path=", "--upload-pack=", "--receive-pack=", "--output=", "-O", "--open-files-in-pager="))
            for tok in rest
        ):
            return False
        sub = ""
        pos = 0
        while pos < len(rest):
            tok = rest[pos]
            if tok in _GIT_VALUE_FLAGS:
                if pos + 1 >= len(rest):
                    return False
                pos += 2
                continue
            if tok.startswith("-"):
                pos += 1
                continue
            sub = tok.casefold()
            break
        return sub in _GIT_READ_SUBCOMMANDS
    return False


def _has_unsafe_shell_syntax(text: str) -> bool:
    quote = ""
    escaped = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in ("\n", "\r"):
            return True
        if escaped:
            escaped = False
            i += 1
            continue
        if quote == "'":
            if ch == "'":
                quote = ""
            i += 1
            continue
        if ch == "\\":
            escaped = True
            i += 1
            continue
        if ch == "`" or (ch == "$" and i + 1 < n and text[i + 1] == "("):
            return True
        if quote == '"':
            if ch == '"':
                quote = ""
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            i += 1
            continue
        if ch in ("<", ">", "(", ")"):
            return True
        if ch == "&":
            if i + 1 < n and text[i + 1] == "&" and (i == 0 or text[i - 1] not in ("|", ";", "&")) and (i + 2 >= n or text[i + 2] != "&"):
                i += 2
                continue
            return True
        if ch == ";" and i + 1 < n and text[i + 1] in (";", "&"):
            return True
        if ch == "|" and i + 1 < n and text[i + 1] == "|" and i + 2 < n and text[i + 2] == "|":
            return True
        i += 1
    return bool(quote)


def is_search_or_read_operand_command(command: str) -> bool:
    """True when every shell segment is a read-only search/inspect command without unsafe shell ops."""
    text = str(command or "").strip()
    if not text or _has_unsafe_shell_syntax(text):
        return False
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|")
        lexer.whitespace_split = True
        lexer.commenters = ""
        tokens = list(lexer)
    except ValueError:
        return False
    if not tokens:
        return False
    segment: list[str] = []
    segments: list[list[str]] = []
    for tok in tokens:
        if tok in _SHELL_SEPARATORS:
            if not segment:
                return False
            segments.append(segment)
            segment = []
        else:
            segment.append(tok)
    if not segment:
        return False
    segments.append(segment)
    return all(_segment_is_readonly_search(seg) for seg in segments)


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
    receipts: object = None,
    target: str = "",
    project: object = None,
    action_shaped_only: bool = False,
) -> str:
    """Command consent check with action-shaped remake filtering and target-scoped receipt."""
    profile_denial = consent_command_reason(command)
    if profile_denial:
        return profile_denial
    body = str(command or "")
    if _REA_VIDEO.search(body):
        return REA_VIDEO_DENIAL

    target_str = target.strip() if isinstance(target, str) else ""

    def _authorized() -> bool:
        if receipt is not None:
            return receipts_authorize_command([receipt], body, target=target_str)
        pool: list[dict[str, object]] = []
        if isinstance(receipts, dict):
            pool.append(receipts)
        elif isinstance(receipts, (list, tuple)):
            pool.extend(item for item in receipts if isinstance(item, dict))
        if project is not None:
            pool.extend(load_rights_receipts(project))
        return receipts_authorize_command(pool, body, target=target_str)

    if action_shaped_only:
        if not is_action_shaped_remake(body):
            return ""
        if _authorized():
            return ""
        return REMAKE_DENIAL
    reason = consent_text_reason(body, receipt=receipt, target=target_str)
    if reason == REMAKE_DENIAL and _authorized():
        return ""
    return reason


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
