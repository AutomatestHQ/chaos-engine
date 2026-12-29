# SPDX-License-Identifier: MIT
"""Opt-in ChaosEngine VR-Glasses 15-Modality, Pediatric Safety & BYOA Clean-Room Governor (+0 B L1)."""
from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping
from typing import Any

ALLOWED_DEPTH_MODELS: frozenset[str] = frozenset({
    "depth-anything-v2-small",
    "depth-anything-v2-small-fp16",
    "video-depth-anything-small",
    "midas-v2.1-small",
})
FIREWALLED_UPSTREAM_LICENSES: frozenset[str] = frozenset({
    "GPL-2.0", "GPL-3.0", "GPL-3.0-only", "GPL-3.0-or-later",
    "LGPL-2.1", "LGPL-3.0", "LGPL-3.0-or-later", "AGPL-3.0",
    "CC-BY-NC-4.0", "PolyForm-Shield-1.0.0", "ARR",
})
_FIREWALLED_LIC_RE = re.compile(
    r"(?:^|[^A-Z0-9])(?:(?:L?GPL|AGPL)(?:V?\d+)?|CC-BY-(?:NC|SA|ND)(?:-\d|\d|$)|POLYFORM|SSPL|BUSL|FSL|MPL|EPL|CDDL|GFDL|ELASTIC-2\.0|NOASSERTION|UNKNOWN|ARR|PROPRIETARY|ALL\s+RIGHTS\s+RESERVED)(?:$|[^A-Z0-9])",
    re.I,
)
_HEX_RE = re.compile(r"^#?(?:[0-9A-F]{3,4}|[0-9A-F]{6}|[0-9A-F]{8})\Z", re.I)
_HYPHEN_NORM = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-"})
_FORBIDDEN_PERMS_UPPER: frozenset[str] = frozenset({
    "ANDROID.PERMISSION.CAMERA",
    "ANDROID.PERMISSION.RECORD_AUDIO",
    "ANDROID.PERMISSION.QUERY_ALL_PACKAGES",
})
_BANNED_RGB: frozenset[str] = frozenset({"005596", "0066B2"})
BANNED_BRAND_HEXES: frozenset[str] = frozenset({"#" + x for x in _BANNED_RGB})
REQUIRED_MOJANG_NOTICE = "NOT AN OFFICIAL MINECRAFT PRODUCT. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT."


def _has_ctrl(s: str) -> bool:
    return any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in s)


def _num(v: object) -> float | None:
    if type(v) not in (int, float):
        return None
    try:
        fv = float(v)
    except OverflowError:
        return None
    return fv if math.isfinite(fv) else None


def _seq(spec: Mapping[str, Any], key: str, violations: list[str]) -> list[object]:
    if key not in spec:
        return []
    raw = spec[key]
    if not isinstance(raw, (list, tuple, set, frozenset)):
        violations.append(f"BAD_LIST:{key}")
        return []
    return list(raw)


def audit_vr_experience_manifest(spec: Mapping[str, Any]) -> dict[str, Any]:
    """Audits a VR experience & BYOA manifest against pediatric comfort, Caliber v2.0, and SPDX laws."""
    if not isinstance(spec, Mapping):
        return {"ok": False, "violations": ["BAD_SPEC"], "l1_budget_delta_bytes": 0}
    violations: list[str] = []

    parallax = _num(spec.get("max_parallax_deg", 0.0))
    if parallax is None or parallax < 0.0 or parallax > 1.5:
        violations.append(f"PARALLAX_CAP_VIOLATION:{spec.get('max_parallax_deg')}")

    flashes_hz = _num(spec.get("max_flash_hz", 0.0))
    if flashes_hz is None or flashes_hz < 0.0 or flashes_hz > 3.0:
        violations.append(f"WCAG_231_FLASH_VIOLATION:{spec.get('max_flash_hz')}")

    audio_dba = _num(spec.get("max_audio_dba", 82.0))
    if audio_dba is None or audio_dba < 0.0 or audio_dba > 82.0:
        violations.append(f"ACOUSTIC_CAP_VIOLATION:{spec.get('max_audio_dba')}")

    ipd_min = _num(spec.get("kid_ipd_min_mm", 50.0))
    ipd_max = _num(spec.get("kid_ipd_max_mm", 70.0))
    if ipd_min is None or ipd_max is None or not (40.0 <= ipd_min <= 60.0 <= ipd_max <= 80.0) or ipd_max <= ipd_min:
        violations.append(f"CARDOO_IPD_RANGE_VIOLATION:{spec.get('kid_ipd_min_mm')}..{spec.get('kid_ipd_max_mm')}")

    raw_depth = spec.get("depth_model_id", "depth-anything-v2-small")
    depth_model = raw_depth.strip().lower() if isinstance(raw_depth, str) and not _has_ctrl(raw_depth) else ""
    if depth_model not in ALLOWED_DEPTH_MODELS:
        violations.append(f"NON_PERMISSIVE_OR_OVERSIZED_DEPTH_MODEL:{raw_depth}")

    for perm in _seq(spec, "android_permissions", violations):
        if not isinstance(perm, str) or not perm.strip() or _has_ctrl(perm):
            violations.append(f"COPPA_PERMISSION_INVALID:{perm}")
        elif perm.strip().upper() in _FORBIDDEN_PERMS_UPPER:
            violations.append(f"COPPA_PERMISSION_FORBIDDEN:{perm.strip()}")

    for lic in _seq(spec, "vendored_licenses", violations):
        if not isinstance(lic, str) or not lic.strip() or _has_ctrl(lic):
            violations.append(f"COPYLEFT_OR_NC_VENDOR_INVALID:{lic}")
        elif _FIREWALLED_LIC_RE.search(lic.strip().translate(_HYPHEN_NORM)):
            violations.append(f"COPYLEFT_OR_NC_VENDOR_TAINT:{lic.strip()}")

    for hx in _seq(spec, "palette_hexes", violations):
        if not isinstance(hx, str) or not hx.strip() or _has_ctrl(hx) or not _HEX_RE.fullmatch(hx.strip()):
            violations.append(f"BANNED_LEGACY_HEX_INVALID:{hx}")
        else:
            norm = hx.strip().upper().removeprefix("#")
            if (len(norm) == 6 and norm in _BANNED_RGB) or (len(norm) == 8 and (norm[:6] in _BANNED_RGB or norm[2:] in _BANNED_RGB)):
                violations.append(f"BANNED_LEGACY_HEX:{hx.strip()}")

    raw_commits = spec.get("commits_mojang_assets_to_git", False)
    if not isinstance(raw_commits, bool) or raw_commits:
        violations.append("MOJANG_ASSET_REDISTRIBUTION_FORBIDDEN")

    raw_byoa = spec.get("enables_minecraft_byoa", False)
    if not isinstance(raw_byoa, bool):
        violations.append("BYOA_FLAG_INVALID")
    elif raw_byoa:
        mobs = spec.get("canonical_mob_rigs", 0)
        if type(mobs) is not int or mobs < 16:
            violations.append("KNOCKOFF_INCOMPLETE_CHARACTER_SET")
        notice = spec.get("disclaimer", "")
        if not isinstance(notice, str) or _has_ctrl(notice) or notice.strip() != REQUIRED_MOJANG_NOTICE:
            violations.append("MISSING_MOJANG_NON_AFFILIATION_NOTICE")

    return {"ok": len(violations) == 0, "violations": violations, "l1_budget_delta_bytes": 0}
