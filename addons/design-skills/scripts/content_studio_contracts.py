#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Clean-room Content & Motion Studio Contracts (+0 B L1; opt-in design-skills add-on).

Distills verified, permissive architectural invariants across:
- claude-video (caption-first silent-interval no-ASR-fallback guard)
- openmotion (DESIGN.md + MOTION.md + motion-package.json SHA-256 local-asset contract)
- hyperframes v0.10.64-v0.10.65 (CSS custom-property ID injection sanitizer)
- youtube-agent-skill & instagram-agent-skill (format-separated own-channel median outlier ratio,
  {{your_number}} anti-fabrication check, Arabic-safe zero-width sanitizer, and non-destructive
  AI-slop rhetoric flags with honest empirical AUC disclosure).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import statistics
from typing import Any, Mapping, Sequence

_CSS_VAR_ID_RE = re.compile(r"^--?[A-Za-z_][A-Za-z0-9_-]{0,63}$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_UNVERIFIED_METRIC_PLACEHOLDER_RE = re.compile(r"\{\{\s*([^}]+?)\s*\}\}")
# Strip zero-width invisible watermarking/junk chars while preserving Arabic BiDi controls (U+061C, U+200E, U+200F).
_ZERO_WIDTH_STRIP_RE = re.compile(r"[\u200B\u200C\u200D\u2060\uFEFF]")
_SLOP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("contrast_cliche", re.compile(r"\bit'?s\s+not\s+just\s+[^,.!?]{2,40},\s*it'?s\b", re.IGNORECASE)),
    ("three_shouted_openers", re.compile(r"^\s*(?:[A-Z]{2,}[!.]\s+){3}")),
    ("follow_bait", re.compile(r"\b(?:follow\s+for\s+part\s+2|comment\s+[A-Z0-9]{2,}\s+and\s+i'?ll\s+dm)\b", re.IGNORECASE)),
)


def should_trigger_asr_fallback(
    *,
    has_native_captions: bool,
    cues_in_window: int,
    asr_backend: str = "none",
) -> bool:
    """Caption-first invariant: when native captions exist on media, silent windows must not trigger ASR hallucination."""
    if has_native_captions:
        return False
    if asr_backend.strip().lower() in {"", "none", "off", "disabled"}:
        return False
    return cues_in_window == 0


def validate_css_custom_property_id(var_id: str) -> bool:
    """Reject CSS custom-property identifiers containing ':', ';', '{', '}', or whitespace (HyperFrames #10729 lesson)."""
    if not isinstance(var_id, str):
        return False
    if any(ch in var_id for ch in (":", ";", "{", "}", "\n", "\r", " ", "\t")):
        return False
    return bool(_CSS_VAR_ID_RE.fullmatch(var_id))


def validate_motion_package_dir(pkg_dir: Path) -> dict[str, Any]:
    """Validate 3-artifact motion package (DESIGN.md, MOTION.md, motion-package.json) with SHA-256 local file pins."""
    errors: list[str] = []
    pkg_root = pkg_dir.resolve()
    for req in ("DESIGN.md", "MOTION.md", "motion-package.json"):
        if not (pkg_root / req).is_file():
            errors.append(f"missing_required_file:{req}")
    manifest_path = pkg_root / "motion-package.json"
    checked_assets = 0
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return {"ok": False, "checked_assets": 0, "errors": [f"invalid_json:{exc}"]}
        if not isinstance(manifest, dict):
            return {"ok": False, "checked_assets": 0, "errors": ["invalid_json:root_not_object"]}
        for var_id in (manifest.get("cssVariables") or {}):
            if not validate_css_custom_property_id(str(var_id)):
                errors.append(f"unsafe_css_variable_id:{var_id}")
        for entry in (manifest.get("files") or ()):
            if not isinstance(entry, dict):
                errors.append("invalid_asset_entry")
                continue
            rel = str(entry.get("path") or "").strip()
            expected_sha = str(entry.get("sha256") or "").strip().lower()
            if (
                not rel
                or rel.startswith(("http://", "https://", "//", "/", "\\"))
                or Path(rel).is_absolute()
                or ".." in Path(rel).parts
            ):
                errors.append(f"non_local_or_traversal_asset:{rel}")
                continue
            target = (pkg_root / rel).resolve()
            if not target.is_relative_to(pkg_root):
                errors.append(f"non_local_or_traversal_asset:{rel}")
                continue
            if not target.is_file():
                errors.append(f"missing_asset:{rel}")
                continue
            if not _SHA256_HEX_RE.fullmatch(expected_sha):
                errors.append(f"missing_or_invalid_sha256:{rel}")
                continue
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            if digest != expected_sha:
                errors.append(f"sha256_mismatch:{rel}")
                continue
            checked_assets += 1
    return {"ok": not errors, "checked_assets": checked_assets, "errors": errors}


def sanitize_caption_zero_width(text: str) -> str:
    """Strip zero-width watermark characters while keeping Arabic BiDi controls intact."""
    return _ZERO_WIDTH_STRIP_RE.sub("", text)


def lint_social_copy_epistemic(
    text: str,
    *,
    platform: str = "instagram_reels",
    max_hashtags_ig: int = 5,
) -> dict[str, Any]:
    """Non-destructive social copy linter enforcing unverified-metric flags, hashtag caps, and rhetoric warnings."""
    cleaned = sanitize_caption_zero_width(text)
    unresolved_placeholders = _UNVERIFIED_METRIC_PLACEHOLDER_RE.findall(cleaned)
    hashtags = re.findall(r"(?<!\w)#[\w\u0600-\u06FF]+", cleaned)
    warnings: list[str] = []
    for code, pat in _SLOP_PATTERNS:
        if pat.search(cleaned):
            warnings.append(code)
    if platform == "instagram_reels" and len(hashtags) > max_hashtags_ig:
        warnings.append(f"hashtag_wall:{len(hashtags)}>{max_hashtags_ig}")
    return {
        "ok": len(unresolved_placeholders) == 0 and not any(w.startswith("hashtag_wall:") for w in warnings),
        "sanitized_text": cleaned,
        "stripped_zero_width_count": len(text) - len(cleaned),
        "unresolved_metric_placeholders": unresolved_placeholders,
        "hashtag_count": len(hashtags),
        "warnings": warnings,
        "calibration_disclosure": "heuristic_floor_only:bad_hook_auc=0.83,hit_vs_miss_auc=0.56",
    }


def compute_format_outliers(
    videos: Sequence[Mapping[str, Any]],
    *,
    min_multiple: float = 2.0,
    min_baseline_count: int = 4,
) -> dict[str, Any]:
    """Compute own-channel outlier ratios strictly separated by format ('short_9x16' vs 'long_16x9')."""
    buckets: dict[str, list[Mapping[str, Any]]] = {"short_9x16": [], "long_16x9": []}
    for item in videos:
        fmt = str(item.get("format") or "short_9x16")
        if fmt in buckets and isinstance(item.get("views"), (int, float)):
            buckets[fmt].append(item)

    medians: dict[str, float | None] = {}
    outliers: list[dict[str, Any]] = []
    for fmt, rows in buckets.items():
        if len(rows) < min_baseline_count:
            medians[fmt] = None
            continue
        med = float(statistics.median(float(r["views"]) for r in rows))
        medians[fmt] = round(med, 2)
        if med <= 0:
            continue
        for r in rows:
            ratio = float(r["views"]) / med
            if ratio >= min_multiple:
                outliers.append(
                    {
                        "id": str(r.get("id") or ""),
                        "format": fmt,
                        "views": int(r["views"]),
                        "format_median": round(med, 2),
                        "outlier_multiple": round(ratio, 3),
                    }
                )
    return {"medians": medians, "outliers": outliers}
