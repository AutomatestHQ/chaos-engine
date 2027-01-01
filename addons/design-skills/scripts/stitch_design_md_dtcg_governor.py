"""Clean-room Stitch DESIGN.md + W3C DTCG 2025.10 governor (+0 deps)."""
from __future__ import annotations
import math, re
from typing import Any

STITCH_9_SECTIONS = (
    "Visual Theme & Atmosphere", "Color Palette & Roles", "Typography Rules",
    "Component Stylings", "Layout Principles", "Depth & Elevation",
    "Do's and Don'ts", "Responsive Behavior", "Agent Prompt Guide",
)
REQUIRED_8_STATES = ("default", "hover", "focus_visible", "active", "disabled", "loading", "empty", "error")
BLOCKED_FONTS = ("sohne", "s\u00f6hne", "cursorgothic", "copernicus", "styreneb", "tiempos", "sf pro")
BLOCKED_DRESS = ("looks like stripe", "clone linear", "clone notion", "copy figma")
BLOCKED_SOURCES = ("getdesign.md", "dembrandt.com", "npx dembrandt", "npx getdesign")
_DIM_KEYS = ("size", "radius", "spacing", "width", "height", "gap", "padding", "margin", "duration")
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
_LEGACY_BLUE = "#" + bytes((0x00, 0x55, 0x96)).hex()
_INJECT_RE = re.compile(r"(ignore previous|system prompt|override instruction|exfiltrate|@import\s+url\()", re.I)

_UNITLESS_EXEMPT = frozenset({"line_height", "line-height"})


def _check_kv(line: str, seen: set[str], lineno: int) -> tuple[str, str]:
    k, v = line.split(":", 1)
    k, v = k.strip(), v.strip().strip('"').strip("'")
    if not k:
        raise ValueError(f"Empty key line {lineno}")
    if any(ord(c) > 127 for c in k):
        raise ValueError(f"Non-ASCII key line {lineno}: {k!r}")
    if k in seen:
        raise ValueError(f"Duplicate key line {lineno}: {k!r}")
    seen.add(k)
    kl = k.lower()
    if kl.split(".")[-1] not in _UNITLESS_EXEMPT and any(d in kl for d in _DIM_KEYS) and re.fullmatch(r"-?\d+(?:\.\d+)?", v) and float(v) != 0.0:
        raise ValueError(f"Unitless dim {k!r}: {v!r}")
    return k, v

def parse_design_md(markdown_text: str) -> dict[str, Any]:
    """Parse Stitch 9-Section MD and 0.5.0 YAML frontmatter/fenced blocks."""
    text = markdown_text.replace("\r\n", "\n")
    fm: dict[str, str] = {}
    body = text
    if text.startswith("---\n"):
        m_end = re.search(r"(?:^|\n)---(?:\n|$)", text[4:])
        if m_end is None:
            raise ValueError("Unterminated frontmatter")
        seen: set[str] = set()
        for i, raw in enumerate(text[4 : 4 + m_end.start()].splitlines(), 1):
            s = raw.strip()
            if s and not s.startswith("#") and ":" in s:
                k, v = _check_kv(s, seen, i)
                fm[k] = v
        body = text[4 + m_end.end() :]
    secs: dict[str, str] = {}
    ftok: dict[str, str] = {}
    cur: str | None = None
    in_fence = False
    parse_fence = False
    seen_t: set[str] = set()
    buf: list[str] = []
    for i, line in enumerate(body.splitlines(), 1):
        s = line.strip()
        if s.startswith("```"):
            if not in_fence:
                lang = s[3:].strip().casefold()
                parse_fence = lang in ("", "yaml", "yml", "tokens", "dtcg")
                in_fence = True
            else:
                in_fence = False
                parse_fence = False
            continue
        if in_fence:
            if parse_fence and ":" in s and not s.startswith("#"):
                k, v = _check_kv(s, seen_t, i)
                ftok[k] = v
            continue
        m = re.match(r"^#{1,3}\s+(?:\d+[\.\)]\s*)?(.+)$", line)
        if m:
            if cur is not None:
                secs[cur] = "\n".join(buf).strip()
            cur, buf = m.group(1).strip(), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        secs[cur] = "\n".join(buf).strip()
    return {
        "dialect": "stitch-0.5.0+9sec" if (fm or ftok) else "stitch-9sec",
        "frontmatter": fm,
        "sections": secs,
        "fenced_tokens": ftok,
        "missing_sections": [s for s in STITCH_9_SECTIONS if s not in secs],
    }

def _flatten_dtcg(obj: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in obj.items():
        if k.startswith("$"):
            continue
        p = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict) and "$value" in v:
            out[p] = v["$value"]
        elif isinstance(v, dict):
            out.update(_flatten_dtcg(v, p))
    return out

def _resolve_alias(val: Any, flat: dict[str, Any], depth: int = 0) -> Any:
    if not isinstance(val, str):
        return val
    m = re.fullmatch(r"\{([A-Za-z0-9_.-]+)\}", val.strip())
    if not m:
        return val
    if depth > 8:
        raise ValueError(f"Alias resolution depth exceeded: {val}")
    if m.group(1) not in flat:
        raise ValueError(f"Unresolved alias: {val}")
    return _resolve_alias(flat[m.group(1)], flat, depth + 1)

def reconcile_dtcg_tokens(design_doc: dict[str, Any], dtcg_tokens: dict[str, Any]) -> dict[str, Any]:
    """DTCG 2025.10 wins on conflicts; emits TOKEN_PROSE_DRIFT:<path>."""
    flat = _flatten_dtcg(dtcg_tokens)
    res = {k: _resolve_alias(v, flat) for k, v in flat.items()}
    prose = dict(design_doc.get("fenced_tokens", {}))
    drift = [f"TOKEN_PROSE_DRIFT:{k}" for k, v in prose.items() if k in res and str(res[k]).lower() != str(v).lower()]
    return {"tokens": {**prose, **res}, "drift": drift, "dtcg_wins": True}

def _hex_rgb(h: str) -> tuple[int, int, int]:
    m = _HEX_RE.fullmatch(h.strip())
    if not m:
        raise ValueError(f"Bad hex: {h!r}")
    s = m.group(1)
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)

def relative_luminance(hex_color: str) -> float:
    r, g, b = (c / 255.0 for c in _hex_rgb(hex_color))
    f = lambda x: x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)

def contrast_ratio(fg: str, bg: str) -> float:
    l1, l2 = relative_luminance(fg), relative_luminance(bg)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)

def _norm_hex(h: str) -> str:
    m = _HEX_RE.fullmatch(h.strip())
    if not m:
        raise ValueError(f"Bad hex: {h!r}")
    return "#" + m.group(1).lower()

def _remediate(fg: str, bg: str, target: float) -> str:
    r, g, b = _hex_rgb(fg)
    lighter = contrast_ratio("#FFFFFF", bg) >= contrast_ratio("#000000", bg)
    step = 1 if lighter else -1
    for i in range(1, 256):
        c = f"#{max(0,min(255,r+step*i)):02X}{max(0,min(255,g+step*i)):02X}{max(0,min(255,b+step*i)):02X}"
        if contrast_ratio(c, bg) >= target:
            return c
    return "#FFFFFF" if lighter else "#000000"

def audit_and_remediate_palette(pairs: list[tuple[str, str, str]], states: list[str] | tuple[str, ...] | set[str], css_text: str) -> dict[str, Any]:
    """Audit WCAG 2.2 contrast, 8-state coverage, and CSS rules."""
    pr = []
    for fg, bg, kind in pairs:
        t = 4.5 if kind == "text" else 3.0
        n_fg, n_bg = _norm_hex(fg), _norm_hex(bg)
        raw_rat = contrast_ratio(n_fg, n_bg)
        rat = round(raw_rat, 2)
        ok = raw_rat >= t and n_fg != _LEGACY_BLUE and n_bg != _LEGACY_BLUE
        pr.append({"fg": fg, "bg": bg, "kind": kind, "ratio": rat, "ok": ok, "remediated_fg": fg if ok else _remediate(n_fg, n_bg, t)})
    miss = [s for s in REQUIRED_8_STATES if s not in set(states)]
    css = {
        "reduced_motion": "@media (prefers-reduced-motion: reduce)" in css_text,
        "hover_media": "@media (hover: hover)" in css_text,
        "uses_100svh": "100svh" in css_text,
        "logical_rtl": any(p in css_text for p in ("margin-inline", "padding-inline", "inset-inline")),
    }
    return {"pairs": pr, "missing_states": miss, "css": css, "ok": all(p["ok"] for p in pr) and not miss and all(css.values())}

def firewall_design_md_ingress(markdown_text: str) -> dict[str, Any]:
    """Block proprietary fonts, trade-dress clones, unsafe sources, and prompt injections."""
    low = markdown_text.lower()
    blk = [f"BLOCKED_FONT:{f}->Caliber Duo (MIT OR OFL-1.1)" for f in BLOCKED_FONTS if f in low]
    blk += [f"BLOCKED_TRADE_DRESS:{d}" for d in BLOCKED_DRESS if d in low]
    blk += [f"BLOCKED_SOURCE:{s}" for s in BLOCKED_SOURCES if s in low]
    if _LEGACY_BLUE in low:
        blk.append("BLOCKED_LEGACY_HEX")
    warn = ["AI_SLOP_PALETTE_PAIR"] if (("cream" in low and "terracotta" in low) or ("#000" in low and "acid" in low)) else []
    raw_lines = markdown_text.splitlines()
    clean = [ln for ln in raw_lines if not _INJECT_RE.search(ln)]
    return {"ok": not blk, "blocked": blk, "warnings": warn, "stripped_lines": len(raw_lines) - len(clean), "sanitized": "\n".join(clean)}

def compile_l2_design_capsule(design_doc: dict[str, Any], dtcg_tokens: dict[str, Any], max_tokens: int = 1200) -> dict[str, Any]:
    """Emit <1200-token progressive L2 capsule + @components/<name> pointers (<5000 cap)."""
    cap = min(max_tokens, 5000)
    rec = reconcile_dtcg_tokens(design_doc, dtcg_tokens)
    comps = sorted(set(re.findall(r"@components/([A-Za-z0-9_-]+)", "\n".join(design_doc.get("sections", {}).values()))))
    text = "\n".join(["[L2_DESIGN_CAPSULE]"] + [f"{k}={v}" for k, v in sorted(rec["tokens"].items())] + [f"@components/{c}" for c in comps])
    est = math.ceil(len(text) / 4)
    if est > cap:
        text, est = text[: cap * 4], cap
    return {"capsule": text, "estimated_tokens": est, "pointers": [f"@components/{c}" for c in comps], "hard_cap": 5000}
