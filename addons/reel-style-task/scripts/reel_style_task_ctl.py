#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Pure-stdlib controller for addons/reel-style-task (+0 B L1, Python 3.14 floor)."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
import sys
from typing import Any, Mapping, Sequence

MINIMUM_PYTHON: tuple[int, int] = (3, 14)
HOOK_PYTHON_FLOOR: tuple[int, int] = (3, 14)
MAX_VIDEO_MD_BRIEF_BYTES: int = 12_288
MIN_REFERENCE_REELS: int = 2
MAX_REFERENCE_REELS: int = 3

ALLOWED_LICENSES: frozenset[str] = frozenset({"MIT", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause"})
_ALLOWED_LICENSES_UPPER: frozenset[str] = frozenset(item.upper() for item in ALLOWED_LICENSES)
_SPDX_OP_TOKENS: frozenset[str] = frozenset({"AND", "OR", "WITH"})
BANNED_LICENSE_PREFIXES: tuple[str, ...] = ("AGPL", "GPL", "LGPL", "CC-BY-NC", "SSPL", "BUSL")

FIREWALLED_UPSTREAMS: tuple[str, ...] = (
    "heygen-telemetry:npx-hyperframes-events",
    "heygen-pro-upsell:billing-subscribe-templates",
    "heygen-cloud:cloud-render-and-people-reshoot",
    "openmontage:AGPL-3.0",
    "anubhavg-icpl/vibe:CC-BY-NC-SA-4.0",
    "browser-use/video-use:elevenlabs-scribe-cloud",
)

BANNED_COMMAND_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("HEYGEN_TELEMETRY_PHONE_HOME", re.compile(r"hyperframes\s+events\b", re.IGNORECASE)),
    ("HEYGEN_PRO_BILLING_UPSELL", re.compile(r"hyperframes\s+billing\s+subscribe\b", re.IGNORECASE)),
    ("HEYGEN_CLOUD_RENDER_EGRESS", re.compile(r"hyperframes\s+cloud\s+render\b", re.IGNORECASE)),
    ("HEYGEN_AUTH_GATE", re.compile(r"hyperframes\s+auth\s+status\b", re.IGNORECASE)),
    ("ELEVENLABS_CLOUD_ASR_EGRESS", re.compile(r"api\.elevenlabs\.io|ELEVENLABS_API_KEY", re.IGNORECASE)),
    (
        "PIPE_TO_SHELL_INSTALLER",
        re.compile(
            r"(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:env\s+)?(?:(?:/[A-Za-z0-9_./-]+/)?(?:ba|z|da|k)?sh|python3?(?:\.\d+)?)\b"
            r"|\b(?:sudo\s+)?(?:(?:/[A-Za-z0-9_./-]+/)?(?:ba|z|da|k)?sh)\s+<\(\s*(?:curl|wget)\b",
            re.IGNORECASE,
        ),
    ),
)

_SAFE_REEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class ReelStyleTaskError(ValueError):
    """Typed contract violation for mobile reference-reel task governance."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass(frozen=True)
class ReferenceReelSummary:
    reel_id: str
    duration_sec: float
    hook_sec: float
    cuts_per_min: float
    caption_words_per_group: int
    shot_mix: Mapping[str, float]
    creator_handle_redacted: bool = True


def _is_finite_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(float(value))


def _is_permissive_spdx(raw_license: str) -> bool:
    norm = (raw_license or "").strip().upper()
    tokens = [tok for tok in re.split(r"[\s()]+", norm) if tok and tok not in _SPDX_OP_TOKENS]
    if not tokens:
        return False
    for tok in tokens:
        if any(tok.startswith(prefix) for prefix in BANNED_LICENSE_PREFIXES) or "CC-BY-NC" in tok:
            return False
        if tok not in _ALLOWED_LICENSES_UPPER:
            return False
    return True


def audit_skill_bundle(
    *,
    skill_name: str,
    spdx_license: str,
    commands_or_text: str,
    shared_skills_dir: str = "~/.agents/skills",
) -> dict[str, Any]:
    """Validate a candidate video/ASR/FFmpeg skill for license, egress, and shared-dir hygiene."""
    clean_name = (skill_name or "").strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,62}", clean_name):
        raise ReelStyleTaskError("INVALID_SKILL_SLUG", f"Unsafe skill slug: {skill_name!r}")

    lic = (spdx_license or "").strip()
    if not _is_permissive_spdx(lic):
        raise ReelStyleTaskError(
            "LICENSE_FIREWALL_BLOCKED",
            f"Skill {clean_name!r} license {lic!r} is forbidden; require {sorted(ALLOWED_LICENSES)}",
        )

    violations: list[str] = []
    for code, pattern in BANNED_COMMAND_PATTERNS:
        if pattern.search(commands_or_text or ""):
            violations.append(code)
    if violations:
        raise ReelStyleTaskError(
            "TELEMETRY_OR_CLOUD_LOCKIN_BLOCKED",
            f"Skill {clean_name!r} matched banned patterns: {', '.join(violations)}",
        )

    norm_dir = (shared_skills_dir or "").replace("\\", "/")
    if not norm_dir or "\x00" in norm_dir or ".." in norm_dir.split("/"):
        raise ReelStyleTaskError("PATH_TRAVERSAL_BLOCKED", f"Unsafe skills directory: {shared_skills_dir!r}")

    digest = hashlib.sha256(f"{clean_name}|{lic}|{commands_or_text}".encode("utf-8")).hexdigest()
    return {
        "ok": True,
        "skill_name": clean_name,
        "spdx_license": lic,
        "shared_skills_dir": shared_skills_dir,
        "always_loaded_l1_bytes": 0,
        "sha256": digest,
    }


def compile_layered_video_md_brief(
    *,
    topic_prompt: str,
    brand_target: str,
    reels: Sequence[ReferenceReelSummary],
) -> dict[str, Any]:
    """Compile 2-3 reference reels + 1 short topic prompt into a <=12 KiB layered VIDEO.md brief."""
    clean_topic = " ".join((topic_prompt or "").strip().split())
    if not clean_topic or len(clean_topic) > 600:
        raise ReelStyleTaskError("TOPIC_PROMPT_INVALID", "Topic prompt must be 1..600 chars")
    if brand_target not in {"automatest", "one-more-game"}:
        raise ReelStyleTaskError("BRAND_TARGET_INVALID", f"Unsupported brand_target: {brand_target!r}")
    if not (MIN_REFERENCE_REELS <= len(reels) <= MAX_REFERENCE_REELS):
        raise ReelStyleTaskError(
            "REFERENCE_REEL_COUNT_INVALID",
            f"Expected {MIN_REFERENCE_REELS}..{MAX_REFERENCE_REELS} reference reels, got {len(reels)}",
        )

    for r in reels:
        if not _SAFE_REEL_ID_RE.fullmatch(r.reel_id or ""):
            raise ReelStyleTaskError("REEL_ID_INVALID", f"Unsafe reel_id: {r.reel_id!r}")
        if not r.creator_handle_redacted:
            raise ReelStyleTaskError("CREATOR_PII_NOT_SCRUBBED", f"Reel {r.reel_id!r} retained creator identity")
        if (
            not _is_finite_number(r.duration_sec)
            or not _is_finite_number(r.hook_sec)
            or not _is_finite_number(r.cuts_per_min)
            or isinstance(r.caption_words_per_group, bool)
            or not isinstance(r.caption_words_per_group, int)
            or r.duration_sec <= 0
            or r.hook_sec <= 0
            or r.hook_sec > r.duration_sec
            or r.cuts_per_min < 0
            or r.caption_words_per_group < 1
        ):
            raise ReelStyleTaskError("REEL_TIMING_INVALID", f"Invalid timing on reel {r.reel_id!r}")
        for k, v in r.shot_mix.items():
            if not isinstance(k, str) or not _is_finite_number(v) or float(v) < 0:
                raise ReelStyleTaskError("REEL_TIMING_INVALID", f"Invalid shot_mix on reel {r.reel_id!r}")

    median_hook = round(float(statistics.median(r.hook_sec for r in reels)), 2)
    median_cpm = round(float(statistics.median(r.cuts_per_min for r in reels)), 2)
    median_words = int(round(float(statistics.median(r.caption_words_per_group for r in reels))))

    lines = [
        "# VIDEO.md Layered Reference-Reel Task Brief (v1.0)",
        f"- brand_target: `{brand_target}`",
        f"- topic_prompt: {clean_topic}",
        f"- reference_count: `{len(reels)}`",
        "- impersonation_guard: `STRICT_GRAMMAR_ONLY_ZERO_LIKENESS`",
        "",
        "## Layer 1: Consensus Pacing & Motion Grammar",
        f"- hook_window_sec: `{median_hook}`",
        f"- target_cuts_per_min: `{median_cpm}`",
        f"- caption_words_per_group: `{median_words}`",
        "",
        "## Layer 2: Per-Reel Structural Digest",
    ]
    for idx, r in enumerate(reels, start=1):
        mix_json = json.dumps(dict(sorted(r.shot_mix.items())), separators=(",", ":"))
        lines.append(
            f"- ref_{idx} (`{r.reel_id}`): dur=`{r.duration_sec:.1f}s` hook=`{r.hook_sec:.2f}s` "
            f"cpm=`{r.cuts_per_min:.1f}` words=`{r.caption_words_per_group}` mix=`{mix_json}`"
        )

    markdown = "\n".join(lines) + "\n"
    raw_bytes = len(markdown.encode("utf-8"))
    if raw_bytes > MAX_VIDEO_MD_BRIEF_BYTES:
        raise ReelStyleTaskError("VIDEO_MD_BUDGET_EXCEEDED", f"{raw_bytes} B > {MAX_VIDEO_MD_BRIEF_BYTES} B")

    return {
        "brand_target": brand_target,
        "reference_count": len(reels),
        "consensus": {
            "hook_window_sec": median_hook,
            "target_cuts_per_min": median_cpm,
            "caption_words_per_group": median_words,
        },
        "video_md": markdown,
        "byte_length": raw_bytes,
        "brief_sha256": hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chaos reel-style-task add-on controller")
    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_aud = sub.add_parser("audit-skill")
    p_aud.add_argument("--name", required=True)
    p_aud.add_argument("--license", required=True)
    p_aud.add_argument("--text", default="")
    p_aud.add_argument("--skills-dir", default="~/.agents/skills")

    p_cmp = sub.add_parser("compile-brief")
    p_cmp.add_argument("--input-json", type=Path, required=True)

    args = parser.parse_args(argv)
    try:
        if args.subcmd == "audit-skill":
            out = audit_skill_bundle(
                skill_name=args.name,
                spdx_license=args.license,
                commands_or_text=args.text,
                shared_skills_dir=args.skills_dir,
            )
        else:
            payload = json.loads(args.input_json.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or not isinstance(payload.get("reels"), list):
                raise ReelStyleTaskError("BRIEF_INPUT_INVALID", "input-json must contain object with reels list")
            reels = [ReferenceReelSummary(**item) for item in payload["reels"]]
            out = compile_layered_video_md_brief(
                topic_prompt=payload["topic_prompt"],
                brand_target=payload["brand_target"],
                reels=reels,
            )
    except (ReelStyleTaskError, OSError, KeyError, TypeError, ValueError) as exc:
        code = exc.code if isinstance(exc, ReelStyleTaskError) else "INVALID_INPUT"
        sys.stdout.write(json.dumps({"ok": False, "error_code": code, "error": str(exc)}, sort_keys=True) + "\n")
        return 2
    sys.stdout.write(json.dumps(out, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
