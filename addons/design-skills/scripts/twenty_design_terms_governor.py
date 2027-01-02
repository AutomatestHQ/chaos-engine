"""Clean-room DT01-DT20 governor (stdlib only)."""
from __future__ import annotations

import math

TERMS = (
    ("DT01", "Kerning"),
    ("DT02", "Optical centre"),
    ("DT03", "Tabular numbers"),
    ("DT04", "Layout shift"),
    ("DT05", "Tracking"),
    ("DT06", "Optimistic update"),
    ("DT07", "x-height"),
    ("DT08", "Touch target"),
    ("DT09", "Leading"),
    ("DT10", "Origin-aware animation"),
    ("DT11", "OKLCH"),
    ("DT12", "Widow"),
    ("DT13", "Safe area"),
    ("DT14", "Stagger"),
    ("DT15", "Line length"),
    ("DT16", "Affordance"),
    ("DT17", "Combobox"),
    ("DT18", "Interruptible animation"),
    ("DT19", "Progressive disclosure"),
    ("DT20", "Shared element transition"),
)
BLOCKED = ("cc-by-4.0 charles-unslop", "paper shaders", "cc-by-nc-nd", "$249")


def solve_font_fallback_overrides(rx_web: float, rx_local: float, asc: float = 0.8) -> dict[str, float]:
    if not (math.isfinite(rx_web) and math.isfinite(rx_local) and math.isfinite(asc)):
        raise ValueError("font fallback metrics must be finite")
    if rx_web <= 0 or rx_local <= 0 or asc <= 0:
        raise ValueError("x-height ratios and ascent must be positive")
    sa = rx_web / rx_local
    return {
        "size_adjust_pct": round(sa * 100, 3),
        "ascent_override_pct": round(asc * sa * 100, 3),
        "cls_est": 0.0,
    }


def solve_adaptive_tracking_em(px: float, script: str = "latin") -> float:
    if script.lower().startswith("ar"):
        return 0.0
    return round(max(-0.035, min(0.08, 0.015 - 0.011 * math.log(max(px, 1) / 16))), 5)


def _ok(L: float, C: float, H: float) -> bool:
    h = math.radians(H)
    a, b = C * math.cos(h), C * math.sin(h)
    l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3
    return all(
        0 <= v <= 1
        for v in (
            4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
        )
    )


def clamp_oklch_chroma_srgb(L: float, C: float, H: float, steps: int = 24) -> tuple[float, float, float]:
    if not (math.isfinite(L) and math.isfinite(C) and math.isfinite(H)):
        raise ValueError("OKLCH coordinates must be finite")
    if not (0.0 <= L <= 1.0) or C < 0.0:
        raise ValueError("OKLCH L must be in [0, 1] and C >= 0")
    if _ok(L, C, H):
        return (L, C, H)
    lo, hi = 0.0, max(0.0, C)
    for _ in range(steps):
        mid = 0.5 * (lo + hi)
        if _ok(L, mid, H):
            lo = mid
        else:
            hi = mid
    return (L, round(lo, 6), H)


def compute_origin_aware_transform(
    tr: tuple[float, float, float, float], pp: tuple[float, float, float, float]
) -> tuple[float, float]:
    tx, ty, tw, th = tr
    px, py, pw, ph = pp
    return (
        round(max(0, min(1, ((tx + tw * 0.5) - px) / max(pw, 1))) * 100, 2),
        round(max(0, min(1, ((ty + th * 0.5) - py) / max(ph, 1))) * 100, 2),
    )


def retarget_spring_c1(
    x: float, v: float, target: float, k: float = 180.0, c: float = 26.0, dt: float = 1 / 60
) -> tuple[float, float]:
    if not all(math.isfinite(val) for val in (x, v, target, k, c, dt)) or dt <= 0:
        raise ValueError("spring parameters must be finite and dt positive")
    nv = v + (-k * (x - target) - c * v) * dt
    return (round(x + nv * dt, 6), round(nv, 6))


def compute_capped_stagger_ms(n: int, step_ms: float = 30.0, max_cascade_ms: float = 180.0) -> float:
    if not (math.isfinite(step_ms) and math.isfinite(max_cascade_ms)) or n < 0 or step_ms < 0 or max_cascade_ms < 0:
        raise ValueError("stagger parameters must be finite and non-negative")
    return round(min(step_ms, max_cascade_ms / max(1, n - 1)), 3)


def bind_widow_tail(text: str, min_ratio: float = 0.18, measure_ch: int = 38) -> str:
    w = text.split()
    if len(w) > 1 and len(w[-1]) / max(measure_ch, 1) < min_ratio:
        return " ".join(w[:-2] + [f"{w[-2]}\u00a0{w[-1]}"])
    return text


def audit_shared_element_flip(names: list[str] | tuple[str, ...], radius_px: float, scale: float) -> dict:
    return {
        "unique_names": len(names) == len(set(names)),
        "compensated_radius_px": round(radius_px / max(scale, 0.01), 3),
        "props": ("transform", "opacity"),
    }


def check_spdx_firewall(label: str) -> bool:
    l = label.lower()
    return not any(t in l for t in BLOCKED)
