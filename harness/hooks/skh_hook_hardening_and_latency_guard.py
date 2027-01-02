#!/usr/bin/env python3
"""ADR-SKH-003 10-host hook hardening: Win9009 stub fallback, Stop<=8 cap, receipt bind & drift check.

Pure Python stdlib; zero banned hot-path imports.
"""
from __future__ import annotations

import hashlib
import hmac
import math
import re
from typing import Any, Mapping
import unicodedata

WIN_STORE_STUB_EXIT_CODE: int = 9009
MAX_STOP_HOOK_RECURSION: int = 8
LATENCY_REGRESSION_RATIO: float = 1.20

DEFAULT_HOOK_P95_BASELINES_MS: dict[str, float] = {
    "linux": 28.0,
    "windows": 54.0,
    "macos": 34.0,
}

_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_WIN_APPS_PYTHON_RE = re.compile(r"(?:^|\\)windowsapps\\python(?:w|3(?:\.\d+)?)?(?:\.exe)?$")
_INVISIBLE_RE = re.compile(
    r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e"
    r"\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0100-\U000e01ef]"
)


def _strip_invisible(text: str) -> str:
    return "".join(ch for ch in _INVISIBLE_RE.sub("", text) if unicodedata.category(ch) != "Cf")


def resolve_windows_python_fallback(candidate_path: str, probe_exit_code: int) -> list[str]:
    """Resolve Windows Store Python alias stub (exit 9009 / WindowsApps) to ['py', '-3']."""
    if not isinstance(candidate_path, str):
        raise TypeError("candidate_path must be a str")
    if "\x00" in candidate_path:
        raise ValueError("candidate_path must not contain NUL bytes")
    if isinstance(probe_exit_code, bool) or not isinstance(probe_exit_code, int):
        raise ValueError("probe_exit_code must be an integer")
    cleaned = _strip_invisible(candidate_path).strip()
    if probe_exit_code == WIN_STORE_STUB_EXIT_CODE:
        return ["py", "-3"]
    if not cleaned:
        raise ValueError("candidate_path must not be empty")
    norm = re.sub(r"\\+", r"\\", cleaned.replace("/", "\\")).lower()
    if _WIN_APPS_PYTHON_RE.search(norm):
        return ["py", "-3"]
    return [cleaned]


def evaluate_stop_hook_recursion(stop_hook_active_depth: int) -> dict[str, Any]:
    """Enforce hard Stop-hook recursion cap (stop_hook_active <= 8)."""
    if (
        isinstance(stop_hook_active_depth, bool)
        or not isinstance(stop_hook_active_depth, int)
        or stop_hook_active_depth < 0
    ):
        raise ValueError("stop_hook_active_depth must be a non-negative integer")
    if stop_hook_active_depth > MAX_STOP_HOOK_RECURSION:
        return {
            "allow_continue": False,
            "exit_code": 2,
            "reason": "STOP_HOOK_RECURSION_CAP_EXCEEDED",
        }
    return {"allow_continue": True, "exit_code": 0, "reason": "OK"}


def mint_session_skill_receipt(session_id: str, skill_slug: str, content_sha256: str) -> str:
    """Mint a session-bound SHA-256 skill read receipt (ce-skill-receipt-v2)."""
    if not isinstance(session_id, str) or not isinstance(skill_slug, str) or not isinstance(content_sha256, str):
        raise TypeError("session_id, skill_slug, and content_sha256 must be strings")
    if "\x00" in session_id or "\x00" in skill_slug or "\x00" in content_sha256:
        raise ValueError("Receipt inputs must not contain NUL bytes")
    sid = session_id.strip()
    slug = skill_slug.strip().lower()
    csha = content_sha256.strip().lower()
    if not sid or not slug or "|" in sid or "|" in slug or "\n" in sid or "\r" in sid or "\n" in slug or "\r" in slug:
        raise ValueError("Invalid session_id or skill_slug")
    if not _HEX64_RE.match(csha):
        raise ValueError("Invalid content_sha256 (expected 64 lowercase hex chars)")
    return hashlib.sha256(f"ce-skill-receipt-v2|{sid}|{slug}|{csha}".encode("utf-8")).hexdigest()


def verify_session_skill_receipt(
    receipt_hex: str,
    *,
    active_session_id: str,
    skill_slug: str,
    content_sha256: str,
) -> bool:
    """Verify a session-bound skill read receipt in constant time (fail-closed)."""
    if not isinstance(receipt_hex, str) or "\x00" in receipt_hex:
        return False
    candidate = receipt_hex.strip().lower()
    if not _HEX64_RE.match(candidate):
        return False
    try:
        expected = mint_session_skill_receipt(active_session_id, skill_slug, content_sha256)
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(candidate, expected)


def parse_live_skill_frontmatter(markdown_text: str) -> dict[str, str]:
    """Parse live SKILL.md YAML frontmatter fail-closed on missing block or duplicate keys."""
    if not isinstance(markdown_text, str):
        raise TypeError("markdown_text must be a str")
    if "\x00" in markdown_text:
        raise ValueError("markdown_text must not contain NUL bytes")
    text = markdown_text.removeprefix("\ufeff")
    m = _FRONTMATTER_RE.match(text)
    if not m:
        raise ValueError("Missing YAML frontmatter block")
    out: dict[str, str] = {}
    for raw_line in m.group(1).splitlines():
        if not raw_line.strip() or raw_line.startswith((" ", "\t", "#")):
            continue
        if ":" not in raw_line:
            continue
        k, v = raw_line.split(":", 1)
        key = k.strip()
        if not key:
            raise ValueError("Empty frontmatter key")
        if key in out:
            raise ValueError(f"Duplicate frontmatter key: {key}")
        val = v.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        out[key] = val
    return out


def check_hook_latency_p95(
    os_name: str,
    observed_p95_ms: float,
    baselines_ms: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Enforce per-OS p95 hook latency regression budget (ceiling = baseline * 1.20)."""
    if not isinstance(os_name, str) or not os_name.strip():
        return {"ok": False, "reason": "Missing os_name"}
    if (
        isinstance(observed_p95_ms, bool)
        or not isinstance(observed_p95_ms, (int, float))
        or not math.isfinite(observed_p95_ms)
        or float(observed_p95_ms) < 0.0
    ):
        return {"ok": False, "reason": "Invalid observed_p95_ms"}
    if baselines_ms is not None and not isinstance(baselines_ms, Mapping):
        return {"ok": False, "reason": "Invalid baselines_ms"}
    raw_table = DEFAULT_HOOK_P95_BASELINES_MS if baselines_ms is None else baselines_ms
    table = {str(k).strip().lower(): v for k, v in raw_table.items()}
    key = os_name.strip().lower()
    base = table.get(key)
    if (
        base is None
        or isinstance(base, bool)
        or not isinstance(base, (int, float))
        or not math.isfinite(base)
        or float(base) <= 0.0
    ):
        return {"ok": False, "reason": f"Missing baseline for {key}"}
    base_f = float(base)
    ceiling = round(base_f * LATENCY_REGRESSION_RATIO, 3)
    return {
        "ok": float(observed_p95_ms) <= ceiling,
        "baseline_ms": base_f,
        "ceiling_ms": ceiling,
    }
