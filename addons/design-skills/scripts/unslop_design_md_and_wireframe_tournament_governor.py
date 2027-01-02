"""Clean-room anti-slop design.md, wireframe gate, OKLCH judge, and N=10 trait tournament."""
from __future__ import annotations

import math
from typing import Any

FIREWALLED_UPSTREAMS: frozenset[str] = frozenset({
    "heydamir/unslop",
    "charles-unslop",
    "0design/unslop-skill",
    "Logiaweb/limora-unslop",
    "yassardaffa1427-ai/unslop-uiux-by-yasra",
    "theclaymethod/unslop",
    "kubandam/ui-design",
})
SURFACE_TASTE_PROFILES: dict[str, dict[str, Any]] = {
    "enterprise_saas": {"allow": frozenset({"dense_tables"}), "min_contrast": 4.5},
    "docs_editorial": {"allow": frozenset({"longform_serif"}), "min_contrast": 7.0},
    "terminal_tui": {"allow": frozenset({"monospace_grid", "status_key_4color"}), "min_contrast": 4.5},
    "studio_course": {"allow": frozenset({"pip_frame", "topic_hud"}), "min_contrast": 4.5},
    "arcade_gaming_hud": {"allow": frozenset({"cyan_gold_hud_accent", "pixel_companion"}), "min_contrast": 4.5},
    "vr_spatial": {"allow": frozenset({"vergence_safe_rim_cue"}), "min_contrast": 4.5},
}
DEFAULT_STOP_BANS: tuple[tuple[str, str], ...] = (
    ("purple_cyberpunk_gradient", "neutral surface + single accent"),
    ("eyebrow_pill_clutter", "direct H1 heading"),
    ("fake_stat_banner", "verified live metrics"),
    ("infinite_bounce", "single settle <= 240ms"),
    ("hype_copy", "factual user outcome"),
    ("glassmorphism_overload", "solid surface + 1px border"),
    ("rainbow_badge_soup", "semantic status badges only"),
    ("emoji_nav_slop", "text or geometric icons"),
    ("nested_card_hell", "spacing + single divider"),
    ("unbounded_glow", "subtle elevation delta"),
    ("mystery_meat_icon", "accessible icon label"),
    ("decorative_box_bloat", "4px negative space"),
    ("flat_neon_backdrop", "saturated hue on CTA only"),
    ("low_contrast_ghost_text", "WCAG 2.2 AA >= 4.5:1"),
)
DEFAULT_PREFS: tuple[str, ...] = (
    "4px grid",
    "start-aligned axis",
    "luminance before hue",
    "single primary CTA",
    "tabular numerals",
    "reduced-motion safe",
)
_SLOP_KW = {
    "eyebrow_pill_clutter": ("eyebrow-pill", "badge-above-title"),
    "hype_copy": ("revolutionary", "game-changing", "10x your", "unlock the power"),
    "fake_stat_banner": ("99.999%", "10m+ users"),
}


def compile_design_md_constraints(md_text: str, profile: str) -> dict[str, Any]:
    if profile not in SURFACE_TASTE_PROFILES:
        raise ValueError(f"Unknown profile: {profile}")
    allow = SURFACE_TASTE_PROFILES[profile]["allow"]
    stops, prefs, sec = [], [], ""
    for raw in md_text.splitlines():
        s = raw.strip()
        if s.startswith("## "):
            lo = s[3:].lower()
            sec = "stop" if "stop using" in lo else "pref" if "preferences" in lo else ""
        elif s.startswith("- ") and s[2:].strip():
            (stops if sec == "stop" else prefs if sec == "pref" else []).append(s[2:].strip())
    bmap = dict(DEFAULT_STOP_BANS)
    rules = []
    for item in stops:
        bid = item.split(":", 1)[0].strip()
        if bid not in allow:
            rules.append((bid, item.split(":", 1)[1].strip() if ":" in item else bmap.get(bid, "profile-compliant alt")))
    if not rules:
        rules = [(b, r) for b, r in DEFAULT_STOP_BANS if b not in allow]
    prefs = prefs or list(DEFAULT_PREFS)
    return {"profile": profile, "allow": sorted(allow), "rules": rules, "preferences": prefs}


def verify_greyscale_wireframe_stage(spec: dict[str, Any]) -> dict[str, Any]:
    err: list[str] = []
    mc = float(spec.get("max_oklch_chroma", 1.0))
    raw_ts = [float(x) for x in spec.get("luminance_tiers", ())]
    fc, gx = float(spec.get("primary_focal_ratio", 0.0)), int(spec.get("grid_px", -1))
    al, jk = float(spec.get("start_aligned_ratio", 0.0)), float(spec.get("jakob_score", 0.0))
    if not (math.isfinite(mc) and 0.0 <= mc <= 0.008):
        err.append("chroma")
    if len(raw_ts) < 3 or any(not (math.isfinite(x) and 0.0 <= x <= 1.0) for x in raw_ts):
        dl = 0.0
        err.append("tiers")
    else:
        ts = sorted(raw_ts)
        dl = min(b - a for a, b in zip(ts, ts[1:]))
        if not math.isfinite(dl) or dl < 0.14:
            err.append("tiers")
    if not (math.isfinite(fc) and 0.18 <= fc <= 0.46):
        err.append("focal")
    if gx <= 0 or gx % 4 != 0:
        err.append("grid")
    if not (math.isfinite(al) and 0.75 <= al <= 1.0):
        err.append("align")
    if not (math.isfinite(jk) and 0.75 <= jk <= 1.0):
        err.append("jakob")
    return {"ok": not err, "min_delta_L": round(dl, 4), "reasons": err}


def _oklch_rgb(L: float, C: float, h: float) -> tuple[float, float, float]:
    hr = math.radians(h)
    a, b = C * math.cos(hr), C * math.sin(hr)
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l3, m3, s3 = l_**3, m_**3, s_**3
    return (
        4.0767416621 * l3 - 3.3077115913 * m3 + 0.2309699292 * s3,
        -1.2684380046 * l3 + 2.6097574011 * m3 - 0.3413193965 * s3,
        -0.0041960863 * l3 - 0.7034186147 * m3 + 1.7076147010 * s3,
    )


def in_srgb_gamut_oklch(L: float, C: float, h: float) -> bool:
    if not (math.isfinite(L) and math.isfinite(C) and math.isfinite(h)):
        return False
    return 0.0 <= L <= 1.0 and C >= 0.0 and all(-1e-6 <= c <= 1.0 + 1e-6 for c in _oklch_rgb(L, C, h))


def audit_oklch_and_contrast(L: float, C: float, h: float, bg_hex: str) -> dict[str, Any]:
    if not (math.isfinite(L) and math.isfinite(C) and math.isfinite(h)):
        raise ValueError("non-finite OKLCH coordinates")
    r, g, b = (min(1.0, max(0.0, c)) for c in _oklch_rgb(L, C, h))
    fg = 0.2126 * r + 0.7152 * g + 0.0722 * b
    hx = bg_hex.strip().lstrip("#")
    if len(hx) == 3:
        hx = "".join(ch * 2 for ch in hx)
    if len(hx) != 6:
        raise ValueError(f"invalid bg_hex: {bg_hex!r}")
    lin = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    br, bg_, bb = (lin(int(hx[i : i + 2], 16) / 255.0) for i in (0, 2, 4))
    bl = 0.2126 * br + 0.7152 * bg_ + 0.0722 * bb
    ratio = (max(fg, bl) + 0.05) / (min(fg, bl) + 0.05)
    return {
        "in_srgb_gamut": in_srgb_gamut_oklch(L, C, h),
        "wcag_contrast": round(ratio, 3),
        "aa_pass": ratio >= 4.5,
        "polarity_delta": round(fg - bl, 4),
    }


def run_ten_variation_trait_tournament(variants: list[dict[str, Any]], full_tok_each: int = 1200) -> dict[str, Any]:
    if len(variants) != 10:
        raise ValueError("Need 10 variants")
    tot = 0
    sets = []
    seen_ids: set[str] = set()
    for v in variants:
        vid = str(v.get("id", "")).strip()
        if not vid or vid in seen_ids:
            raise ValueError("Need 10 distinct non-empty variant IDs")
        seen_ids.add(vid)
        est = int(v.get("est_tokens", 0))
        if not (0 < est <= 140):
            raise ValueError("Token cap 140")
        tot += est
        tags = {str(t).strip() for t in v.get("layout_tags", ()) if str(t).strip()}
        if not tags:
            raise ValueError("layout_tags must be non-empty")
        sets.append(tags)
    md = min(
        1.0 - (len(sets[i] & sets[j]) / len(sets[i] | sets[j]))
        for i in range(10)
        for j in range(i + 1, 10)
    )
    if md < 0.25:
        raise ValueError(f"Low diversity {md:.3f}")
    recomb = {
        f"{ax}_winner_id": max(variants, key=lambda v, a=ax: float(v["scores"][a]))["id"]
        for ax in ("layout", "typography", "palette", "motion")
    }
    sav = 1.0 - tot / (10 * max(1, full_tok_each))
    return {
        "count": 10,
        "min_layout_diversity": round(md, 4),
        "token_savings_ratio": round(sav, 4),
        "savings_ok": sav >= 0.80,
        "recombined": recomb,
    }


def scan_slop_linear(css_text: str, copy_text: str, profile: str = "enterprise_saas") -> dict[str, Any]:
    if profile not in SURFACE_TASTE_PROFILES:
        raise ValueError(f"Unknown profile: {profile}")
    out, i, n = [], 0, len(css_text)
    while i < n:
        if i + 1 < n and css_text[i : i + 2] == "/*":
            end = css_text.find("*/", i + 2)
            i = n if end == -1 else end + 2
        else:
            out.append(css_text[i])
            i += 1
    cc, cp = "".join(out).lower(), copy_text.lower()
    allow, found = SURFACE_TASTE_PROFILES[profile]["allow"], []
    if (
        "purple_cyberpunk_gradient" not in allow
        and "linear-gradient" in cc
        and any(k in cc for k in ("purple", "fuchsia", "#a855f7", "#7c3aed"))
    ):
        found.append("purple_cyberpunk_gradient")
    if "infinite_bounce" not in allow and "infinite" in cc and "bounce" in cc:
        found.append("infinite_bounce")
    for k, toks in _SLOP_KW.items():
        if k not in allow and any(t in (cc if k == "eyebrow_pill_clutter" else cp) for t in toks):
            found.append(k)
    leg = bytes((0x00, 0x55, 0x96)).hex()
    if leg in cc or leg in cp:
        found.append("legacy_blue_hex")
    return {"ok": not found, "profile": profile, "findings": sorted(set(found))}
