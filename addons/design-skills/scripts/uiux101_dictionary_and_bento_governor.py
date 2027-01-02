"""UI/UX 101 & Bento governor."""
from __future__ import annotations

import base64
import math
import re
import struct

B83 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz#$%*+,-.:;=?@[]^_{|}~"
_I = {c: i for i, c in enumerate(B83)}
UIUX_101_PRIMITIVES = {
    "OG01": "Open Graph",
    "GZ02": "Gaze cueing",
    "HD03": "HiDPI images",
    "MC04": "Microcopy",
    "OC05": "Optical center",
    "AF06": "Affordance",
    "FL07": "Front-loading",
    "BH08": "BlurHash",
    "LS09": "Layout shift",
    "ST10": "Semantic tokens",
}
BENTO_6_WIDGETS = (
    "media_turntable",
    "split_flap_departures",
    "rotary_countdown_timer",
    "ambient_weather_tile",
    "analog_vu_recorder",
    "thermal_spend_receipt",
)
FIREWALLED_SOURCES = {
    "charles-unslop": "CC-BY-4.0",
    "juxtopposed/realtimecolors": "CC-BY-NC-ND",
    "heydamir/unslop": "ref",
    "charles-hero-effects/kit/vendor": "vendor",
    "charles-3d-explainers/kit": "kit",
    "interface-craft": "ref",
    "aiforui.dev": "ref",
    "transitions.dev": "ref",
}
_LEAK = re.compile(r"(#[0-9a-fA-F]{3,8}\b|rgba?\s*\(|--primitive-[\w-]+)")
_BAN_CTA = ("submit", "click here", "error", "invalid input")
_BAN_PRE = ("welcome to ", "are you sure you want to ")


def b83_encode(v: int, n: int) -> str:
    if v < 0 or n < 1:
        raise ValueError("neg")
    return "".join(B83[(v // 83**i) % 83] for i in range(n - 1, -1, -1))


def b83_decode(s: str) -> int:
    v = 0
    for c in s:
        if c not in _I:
            raise ValueError(f"invalid base83 char: {c!r}")
        v = v * 83 + _I[c]
    return v


def _s2l(v: float) -> float:
    x = max(0.0, min(1.0, v / 255.0))
    return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4


def _l2s(v: float) -> int:
    x = max(0.0, min(1.0, v))
    s = 12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055
    return int(round(max(0.0, min(1.0, s)) * 255))


def _sp(v: float, e: float) -> float:
    return math.copysign(abs(v) ** e, v)


def _cos(a: int, b: int, n: int) -> float:
    return math.cos(math.pi * a * b / n)


def validate_blurhash(h: object) -> bool:
    if not isinstance(h, str) or len(h) < 6 or any(c not in _I for c in h):
        return False
    s = b83_decode(h[0])
    return len(h) == 4 + 2 * (s % 9 + 1) * (s // 9 + 1)


def encode_blurhash(px, w: int, h: int, xc: int = 4, yc: int = 3) -> str:
    if w < 1 or h < 1 or not (1 <= xc <= 9 and 1 <= yc <= 9):
        raise ValueError("invalid dimensions or components")
    fl = [p for r in px for p in r] if px and isinstance(px[0][0], (tuple, list)) else list(px)
    if len(fl) != w * h:
        raise ValueError("pixel count mismatch")
    ln = [(_s2l(r), _s2l(g), _s2l(b)) for r, g, b in fl]
    fs = [
        tuple(
            ((1 if i == j == 0 else 2) / (w * h))
            * sum(_cos(i, x, w) * _cos(j, y, h) * ln[y * w + x][k] for y in range(h) for x in range(w))
            for k in range(3)
        )
        for j in range(yc)
        for i in range(xc)
    ]
    dc, ac = fs[0], fs[1:]
    qm = int(max(0, min(82, math.floor(max(abs(c) for f in ac for c in f) * 166 - 0.5)))) if ac else 0
    mv = (qm + 1) / 166 if ac else 1.0
    q = lambda c: int(max(0, min(18, math.floor(_sp(c / mv, 0.5) * 9 + 9.5))))
    dci = (_l2s(dc[0]) << 16) + (_l2s(dc[1]) << 8) + _l2s(dc[2])
    return "".join(
        [b83_encode(xc - 1 + (yc - 1) * 9, 1), b83_encode(qm, 1), b83_encode(dci, 4)]
        + [b83_encode(q(r) * 361 + q(g) * 19 + q(b), 2) for r, g, b in ac]
    )


def decode_blurhash(bh: str, w: int = 8, h: int = 6, punch: float = 1.0):
    if not validate_blurhash(bh):
        raise ValueError("bad")
    if w < 1 or h < 1:
        raise ValueError("invalid dimensions")
    if not (math.isfinite(punch) and punch > 0.0):
        raise ValueError("invalid punch")
    s = b83_decode(bh[0])
    nx, ny = s % 9 + 1, s // 9 + 1
    mv = ((b83_decode(bh[1]) + 1) / 166) * punch
    dc = b83_decode(bh[2:6])
    cs = [(_s2l(dc >> 16), _s2l(dc >> 8 & 255), _s2l(dc & 255))] + [
        tuple(_sp((k - 9) / 9, 2) * mv for k in (v // 361, v // 19 % 19, v % 19))
        for i in range(1, nx * ny)
        for v in (b83_decode(bh[4 + 2 * i : 6 + 2 * i]),)
    ]
    return [
        [
            tuple(
                _l2s(sum(cs[i + j * nx][k] * _cos(i, x, w) * _cos(j, y, h) for j in range(ny) for i in range(nx)))
                for k in range(3)
            )
            for x in range(w)
        ]
        for y in range(h)
    ]


def blurhash_to_bmp_data_uri(bh: str, w: int = 8, h: int = 6, punch: float = 1.0) -> str:
    rows = decode_blurhash(bh, w, h, punch)
    pad = b"\0" * ((4 - w * 3 % 4) % 4)
    px = (
        b"".join(bytes((b, g, r)) for rw in reversed(rows) for r, g, b in rw)
        if not pad
        else b"".join(b"".join(bytes((b, g, r)) for r, g, b in rw) + pad for rw in reversed(rows))
    )
    hd = struct.pack("<2sIHHI", b"BM", 54 + len(px), 0, 0, 54)
    dib = struct.pack("<IIIHHIIIIII", 40, w, h, 1, 24, 0, len(px), 2835, 2835, 0, 0)
    return "data:image/bmp;base64," + base64.b64encode(hd + dib + px).decode()


def polygon_optical_offset(pts) -> tuple[float, float]:
    n = len(pts)
    if n < 3:
        raise ValueError("polygon requires at least 3 vertices")
    cr = [pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n)]
    a2 = sum(cr)
    if abs(a2) < 1e-12:
        raise ValueError("degenerate polygon with zero area")
    cx = sum((pts[i][0] + pts[(i + 1) % n][0]) * cr[i] for i in range(n)) / (3 * a2)
    cy = sum((pts[i][1] + pts[(i + 1) % n][1]) * cr[i] for i in range(n)) / (3 * a2)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return ((min(xs) + max(xs)) / 2 - cx, (min(ys) + max(ys)) / 2 - cy)


def play_triangle_optical_nudge_px(d: float, r: float = 0.5) -> float:
    w = d * r
    return polygon_optical_offset([(0.0, 0.0), (0.0, w), (w, w / 2)])[0]


def hex_to_rgb(hx: str) -> tuple[int, int, int]:
    h = hx.strip().lstrip("#")
    h = "".join(c * 2 for c in h) if len(h) == 3 else h
    if len(h) != 6:
        raise ValueError(f"invalid hex color: {hx!r}")
    return (int(h[:2], 16), int(h[2:4], 16), int(h[4:], 16))


def relative_luminance(c) -> float:
    r, g, b = hex_to_rgb(c) if isinstance(c, str) else c
    return 0.2126 * _s2l(r) + 0.7152 * _s2l(g) + 0.0722 * _s2l(b)


def contrast_ratio(fg, bg) -> float:
    a, b = relative_luminance(fg), relative_luminance(bg)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def srgb_to_oklch(hx: str) -> tuple[float, float, float]:
    r, g, b = (_s2l(c) for c in hex_to_rgb(hx))
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m_ = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s_ = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    b_ = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        math.hypot(a, b_),
        math.degrees(math.atan2(b_, a)) % 360,
    )


def oklch_to_srgb_hex(L: float, C: float, h: float) -> str:
    a, b_ = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
    l_ = (L + 0.3963377774 * a + 0.2158037573 * b_) ** 3
    m_ = (L - 0.1055613458 * a - 0.0638541728 * b_) ** 3
    s_ = (L - 0.0894841775 * a - 1.2914855480 * b_) ** 3
    r = _l2s(4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_)
    g = _l2s(-1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_)
    b = _l2s(-0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_)
    return f"#{r:02X}{g:02X}{b:02X}"


def _ink(bg: str, h: float, c: float, cr: float) -> str:
    dk = relative_luminance(bg) > 0.18
    fb = "#000000" if dk else "#FFFFFF"
    best = fb
    for i in (range(100, -1, -1) if dk else range(101)):
        x = oklch_to_srgb_hex(i / 100, min(c, 0.18), h)
        if contrast_ratio(x, bg) >= cr:
            best = x
            break
    return best if contrast_ratio(best, bg) >= cr else fb


def synthesize_two_seed_dtcg_bento_tokens(sa: str, ss: str) -> dict:
    al, ac, ah = srgb_to_oklch(sa)
    _, sc, sh = srgb_to_oklch(ss)
    ad = oklch_to_srgb_hex(min(al, 0.72), ac, ah)
    tl = oklch_to_srgb_hex(0.94, min(ac * 0.25, 0.05), ah)
    td = oklch_to_srgb_hex(0.24, min(ac * 0.35, 0.08), ah)
    t = lambda v: {"$type": "color", "$value": v}
    oa = lambda bg: "#FFFFFF" if contrast_ratio("#FFFFFF", bg) >= 4.5 else _ink(bg, ah, ac * 0.2, 4.5)
    return {
        "$schema": "https://tr.designtokens.org/format/2025.10/",
        "seeds": {"accent": sa, "surface": ss},
        "modes": {
            "light": {
                "surface": {"base": t(oklch_to_srgb_hex(0.985, min(sc, 0.015), sh)), "tint": t(tl)},
                "accent": {"fill": t(sa)},
                "ink": {
                    "on_tint": t(_ink(tl, ah, ac, 4.5)),
                    "on_tint_aaa": t(_ink(tl, ah, ac, 7.0)),
                    "on_accent": t(oa(sa)),
                },
            },
            "dark": {
                "surface": {"base": t(oklch_to_srgb_hex(0.145, min(sc, 0.02), sh)), "tint": t(td)},
                "accent": {"fill": t(ad)},
                "ink": {
                    "on_tint": t(_ink(td, ah, ac * 0.6, 4.5)),
                    "on_tint_aaa": t(_ink(td, ah, ac * 0.6, 7.0)),
                    "on_accent": t(oa(ad)),
                },
            },
        },
    }


def audit_uiux101_surface(sp: dict) -> dict:
    cta = str(sp.get("cta_text", "")).strip()
    hd = str(sp.get("heading", "")).lower()
    css = str(sp.get("component_css", ""))
    cw, nw = int(sp.get("client_w", 0)), int(sp.get("natural_w", 0))
    dpr = float(sp.get("dpr", 1))
    res_px = float(sp.get("residual_px", 9))
    focus_c = float(sp.get("focus_ring_contrast", 0))
    cls_val = float(sp.get("cls", 1))
    ck = {
        "OG01": (
            sp.get("og_width") == 1200
            and sp.get("og_height") == 630
            and str(sp.get("og_image_url", "")).startswith("https://")
            and 0 < len(str(sp.get("og_title", ""))) <= 60
            and sp.get("twitter_card") == "summary_large_image"
        ),
        "GZ02": bool(sp.get("points_to_cta")) and bool(sp.get("rtl_mirrored")),
        "HD03": (
            bool(sp.get("is_svg"))
            or (
                bool(sp.get("srcset"))
                and bool(sp.get("sizes"))
                and cw > 0
                and math.isfinite(dpr)
                and dpr > 0.0
                and nw >= cw * min(dpr, 2.0)
            )
        ),
        "MC04": len(cta.split()) >= 2 and not any(b in cta.lower() for b in _BAN_CTA),
        "OC05": math.isfinite(res_px) and 0.0 <= res_px <= 0.5 and bool(sp.get("asymmetric_icon_pill_padding")),
        "AF06": (
            int(sp.get("state_count", 0)) >= 8
            and math.isfinite(focus_c)
            and focus_c >= 3
            and int(sp.get("min_hit_px", 0)) >= 40
        ),
        "FL07": bool(hd) and not any(hd.startswith(p) for p in _BAN_PRE),
        "BH08": validate_blurhash(sp.get("blurhash", "")) and bool(sp.get("aspect_locked")),
        "LS09": math.isfinite(cls_val) and cls_val == 0 and bool(sp.get("tabular_nums")) and bool(sp.get("intrinsic_media_dims")),
        "ST10": bool(css) and not _LEAK.search(css) and bool(sp.get("dtcg_tokens")),
    }
    p = [k for k, v in ck.items() if v]
    return {"score": len(p), "total": 10, "passed": p, "failed": [k for k, v in ck.items() if not v], "checks": ck}
