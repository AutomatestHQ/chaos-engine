#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Clean-room creative divergence & anti-slop QC gate for ChaosEngine.

Pure-stdlib implementation (MIT-clean; zero cairosvg/LGPL dependencies).
Implements:
  - Contrastive default-naming & escape-habit audit with standing-rules precedence
  - Lock-safe (0600 POSIX, O_NOFOLLOW, flock/msvcrt) multi-axis creative seed & move ledger
  - SVG legibility, WCAG 2.2 AA contrast, edge-clip & bbox occlusion check + O(1) dual-pass hook
  - Opt-in hand-crafted SVG perturbation with fail-closed caliber-v1 brand guard
  - Prose default-tell linter & anti-slop rulebook self-obedience check
"""
from __future__ import annotations

import argparse
import errno
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
import stat
import statistics
import sys
from typing import Any, Callable
import xml.etree.ElementTree as ET

ET.register_namespace("", "http://www.w3.org/2000/svg")

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_BRAND_PROTECTED = 2

SVG_MAX_BYTES = 200 * 1024
MAX_LEDGER_BYTES = 8 * 1024 * 1024
DEFAULT_HISTORY_CAP = 256
HANDMADE_METHODS = frozenset({"print", "paint", "stamp", "ink", "chalk", "cut-paper"})

LOCKED_BRAND_MARKERS = (
    'data-geometry="caliber-v1"',
    "data-geometry='caliber-v1'",
    "caliber-v1",
    "automatest-lockup",
    "chaos-engine-symbol",
    "chaos-cut-symbol",
    "chaos-hub-symbol",
    "chaos-control-symbol",
    "chaos-terminal-symbol",
    "shaft-engine-symbol",
    "chaos-engine-favicon",
    "chaos-engine-micro",
    "chaosengine-symbol",
    "chaoscut-symbol",
    "shaft-mark-adaptive",
)

CLICHE_SWAP_PATTERNS = (
    r"\bdark\s+instead\s+of\s+light\b",
    r"\blight\s+instead\s+of\s+dark\b",
    r"\bminimal\s+instead\s+of\s+busy\b",
    r"\bbold\s+instead\s+of\s+subtle\b",
    r"\bserif\s+instead\s+of\s+sans\b",
    r"\bwarm\s+instead\s+of\s+cool\b",
    r"\bflat\s+instead\s+of\s+glossy\b",
    r"\bclean\s+instead\s+of\s+cluttered\b",
)

ESCAPE_HABIT_RULES: tuple[tuple[str, str], ...] = (
    ("analog_paper_cream_ground", r"\b(cream\s+paper|aged\s+parchment|unbleached\s+linen|newsprint\s+ground)\b"),
    ("sea_tide_naming_stock", r"\b(solstice|tidal\s+bloom|harbor\s+drift|salt\s+wake|anchor\s+bay|low\s+tide)\b"),
    ("decorative_fake_numbers", r"\b(no\.\s*0*\d{2,4}|fig\.\s*\d+|index\s*0*\d{2,3}|lot\s*#?\d+)\b"),
    ("borrowed_schedule_frame", r"\b(timetable\s+grid|departure\s+board|bus\s+schedule\s+layout)\b"),
    ("borrowed_map_frame", r"\b(transit\s+map\s+motif|subway\s+line\s+diagram|contour\s+map\s+backdrop)\b"),
    ("unmotivated_mono_brutalism", r"\b(raw\s+terminal\s+aesthetic|monospace\s+brutalist)\b"),
    ("forced_distressed_patina", r"\b(torn\s+edge\s+overlay|coffee\s+stain|grunge\s+halftone)\b"),
    ("gratuitous_stamp_decoration", r"\b(rubber\s+stamp\s+seal|approved\s+ink\s+stamp|wax\s+seal\s+badge)\b"),
)

TOURIST_CLICHE_TOKENS = frozenset({
    "eiffel", "gondola", "pyramid", "pagoda", "paper lantern",
    "palm tree", "neon tokyo", "golden gate", "big ben", "colosseum",
})

SEED_AXES: dict[str, dict[str, tuple[str, ...]]] = {
    "visual": {
        "composition": ("asymmetric-left", "diagonal-tension", "cropped-edge", "stacked-band", "offset-center"),
        "material": ("flat-vector", "cut-paper", "risograph", "chalk-board", "linocut", "enamel-plate"),
        "palette_temp": ("cool-mineral", "warm-ochre", "high-key-chalk", "muted-earth", "signal-primary"),
        "scale_contrast": ("micro-caption-macro-mark", "even-editorial", "bleed-headline", "quiet-frame"),
        "local_detail": ("corner-store-awning", "tram-ticket-stub", "chalk-menu-board", "hardware-bin-label", "notebook-margin"),
    },
    "text": {
        "voice": ("dry-observant", "direct-field-note", "curt-editorial", "conversational-technical"),
        "structure": ("single-incident", "question-then-proof", "reverse-chronology", "two-contrasting-facts"),
        "opening": ("concrete-object", "timestamp-action", "misconception-cut", "mid-motion"),
        "cadence": ("short-burst-long-turn", "even-measured", "staccato-lead"),
    },
    "idea": {
        "constraint": ("zero-text-hero", "one-color-plus-ground", "object-only-metaphor", "negative-space-reveal"),
        "angle": ("maintenance-view", "back-of-house", "cost-of-defaults", "small-habit-shift"),
        "audience_hook": ("spot-the-flaw", "before-after-delta", "hidden-tradeoff", "rule-that-breaks"),
    },
}

DEFAULT_STANDING_RULES = ("DESIGN.md", "PRODUCT.md", "caliber-v1")
_XML_DTD_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_FLOAT_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_TRANSLATE_RE = re.compile(r"translate\(\s*([+-]?\d*\.?\d+)(?:[\s,]+([+-]?\d*\.?\d+))?\s*\)")
_NAMED_COLORS = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000",
    "green": "#008000", "blue": "#0000ff", "gray": "#808080", "grey": "#808080",
}


def _is_link_or_junction(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def _safe_parse_svg(svg_text: str) -> ET.Element:
    """Parse SVG rejecting DTD/entity declarations (XML expansion defense)."""
    if _XML_DTD_RE.search(svg_text):
        raise ET.ParseError("DTD/ENTITY declarations forbidden in SVG")
    return ET.fromstring(svg_text)


def has_locked_brand_marker(svg_text: str) -> bool:
    """Return True if an SVG contains immutable Caliber v2.0 or locked brand markers."""
    low = svg_text.lower()
    if any(marker in low for marker in LOCKED_BRAND_MARKERS):
        return True
    try:
        root = _safe_parse_svg(svg_text)
    except ET.ParseError:
        return False
    for el in root.iter():
        for attr in ("data-geometry", "id", "aria-label", "data-product"):
            val = el.attrib.get(attr, "").lower()
            if val and any(marker in val for marker in LOCKED_BRAND_MARKERS):
                return True
    return False


def audit_contrastive_brief(brief: dict[str, Any]) -> dict[str, Any]:
    """Validate contrastive default-naming brief, escape habits, and standing-rules precedence."""
    errors: list[str] = []
    warnings: list[str] = []

    default_pick = str(brief.get("default_pick", "")).strip()
    chosen_move = str(brief.get("chosen_move", "")).strip()
    reason = str(brief.get("project_fact_reason", "")).strip()
    standing_low = {str(r).strip().lower() for r in (brief.get("standing_rules") or DEFAULT_STANDING_RULES)}
    override_approved = bool(brief.get("override_approved", False))
    overrides_raw = brief.get("overrides_rule")
    if isinstance(overrides_raw, (list, tuple, set)):
        override_items = [str(x).strip() for x in overrides_raw if str(x).strip()]
    elif overrides_raw:
        override_items = [str(overrides_raw).strip()]
    else:
        override_items = []

    if not default_pick:
        errors.append("missing_default_pick")
    if not chosen_move:
        errors.append("missing_chosen_move")
    if not reason:
        errors.append("missing_project_fact_reason")

    if default_pick and chosen_move and default_pick.lower() == chosen_move.lower():
        errors.append("chosen_move_equals_default_pick")

    combined = f"{chosen_move} {reason}".lower()
    for pat in CLICHE_SWAP_PATTERNS:
        if re.search(pat, combined):
            errors.append(f"cliche_swap:{pat}")

    escape_hits: list[str] = []
    for name, pat in ESCAPE_HABIT_RULES:
        if re.search(pat, combined):
            escape_hits.append(name)
    if escape_hits:
        warnings.append(f"escape_becomes_default:{','.join(escape_hits)}")

    if not override_approved:
        for rule in override_items:
            if rule.lower() in standing_low:
                errors.append(f"standing_rule_precedence_violation:{rule}")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "escape_habits": escape_hits,
    }


def _lock_fd(fd: int, unlock: bool = False) -> None:
    """Cross-platform exclusive file lock (flock on POSIX, msvcrt on Windows)."""
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        mode = msvcrt.LK_UNLCK if unlock else msvcrt.LK_LOCK
        msvcrt.locking(fd, mode, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN if unlock else fcntl.LOCK_EX)


def _ensure_safe_state_dir(state_dir: Path) -> None:
    if _is_link_or_junction(state_dir):
        raise PermissionError(f"Refusing symlink ledger directory: {state_dir}")
    if state_dir.parent != state_dir and _is_link_or_junction(state_dir.parent):
        raise PermissionError(f"Refusing symlink ledger parent: {state_dir.parent}")
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == "posix" and hasattr(os, "chmod"):
        os.chmod(state_dir, 0o700)


def _open_secure_jsonl(path: Path) -> int:
    """Open or create a JSONL ledger with 0600 POSIX permissions and O_NOFOLLOW."""
    _ensure_safe_state_dir(path.parent)
    if _is_link_or_junction(path):
        raise PermissionError(f"Refusing symlink ledger path: {path}")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(str(path), flags, 0o600)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise PermissionError(f"Refusing symlink ledger path: {path}") from exc
        raise
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        raise PermissionError(f"Refusing non-regular ledger path: {path}")
    if os.name == "posix" and hasattr(os, "fchmod"):
        os.fchmod(fd, 0o600)
    return fd


def _read_jsonl_locked(fd: int) -> tuple[list[dict[str, Any]], int]:
    """Read valid JSONL entries while refusing truncation past MAX_LEDGER_BYTES."""
    st = os.fstat(fd)
    if st.st_size > MAX_LEDGER_BYTES:
        raise ValueError(f"ledger exceeds MAX_LEDGER_BYTES ({st.st_size} > {MAX_LEDGER_BYTES})")
    os.lseek(fd, 0, os.SEEK_SET)
    chunks: list[bytes] = []
    total = 0
    while total < MAX_LEDGER_BYTES:
        chunk = os.read(fd, min(65536, MAX_LEDGER_BYTES - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    raw = b"".join(chunks).decode("utf-8", errors="replace")
    entries: list[dict[str, Any]] = []
    corrupt = 0
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                entries.append(obj)
            else:
                corrupt += 1
        except json.JSONDecodeError:
            corrupt += 1
    return entries, corrupt


def _write_jsonl_locked(fd: int, entries: list[dict[str, Any]]) -> None:
    """Rewrite locked JSONL ring buffer writing before truncating tail."""
    payload = ("\n".join(json.dumps(e, sort_keys=True) for e in entries) + "\n").encode("utf-8") if entries else b""
    if len(payload) > MAX_LEDGER_BYTES:
        raise ValueError(f"ledger payload exceeds MAX_LEDGER_BYTES ({len(payload)})")
    os.lseek(fd, 0, os.SEEK_SET)
    view = memoryview(payload)
    written = 0
    while written < len(payload):
        n = os.write(fd, view[written:])
        if n <= 0:
            raise OSError("short write to JSONL ledger")
        written += n
    os.ftruncate(fd, len(payload))
    os.fsync(fd)


def _token_bigrams(text: str) -> set[tuple[str, ...]]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    if not tokens:
        return set()
    grams: set[tuple[str, ...]] = {(t,) for t in tokens}
    for i in range(len(tokens) - 1):
        grams.add((tokens[i], tokens[i + 1]))
    return grams


def jaccard_similarity(a: str, b: str) -> float:
    sa, sb = _token_bigrams(a), _token_bigrams(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def roll_creative_seed(
    mode: str,
    state_dir: Path,
    *,
    keep: dict[str, str] | None = None,
    only: str | None = None,
    rng: Any | None = None,
    max_history: int = DEFAULT_HISTORY_CAP,
) -> dict[str, Any]:
    """Generate lock-safe, anti-repeat creative seed axes with local-detail guardrails."""
    if mode not in SEED_AXES:
        raise ValueError(f"Unsupported mode: {mode!r}")
    chooser = rng or secrets.SystemRandom()
    keep = dict(keep or {})
    axes_spec = SEED_AXES[mode]

    if only and only not in axes_spec:
        raise ValueError(f"Unknown axis {only!r} for mode {mode!r}")

    hist_path = Path(state_dir) / "history.jsonl"
    fd = _open_secure_jsonl(hist_path)
    locked = False
    try:
        _lock_fd(fd, unlock=False)
        locked = True
        entries, corrupt_count = _read_jsonl_locked(fd)
        recent = [e for e in entries if e.get("mode") == mode][-16:]
        recent_sigs = {json.dumps(e.get("seed", {}), sort_keys=True) for e in recent}

        chosen: dict[str, str] = {}
        target_axes = [only] if only else list(axes_spec.keys())
        for _ in range(8):
            candidate: dict[str, str] = {}
            for axis in target_axes:
                val = str(keep[axis]).strip() if axis in keep else chooser.choice(list(axes_spec[axis]))
                low_val = val.lower()
                if any(tok in low_val for tok in TOURIST_CLICHE_TOKENS):
                    raise ValueError(f"Tourist cliche blocked on axis {axis!r}: {val!r}")
                candidate[axis] = val
            sig = json.dumps(candidate, sort_keys=True)
            chosen = candidate
            if sig not in recent_sigs:
                break

        entries.append({"mode": mode, "seed": chosen})
        entries = [] if max_history <= 0 else entries[-max_history:]
        _write_jsonl_locked(fd, entries)
        return {
            "mode": mode,
            "seed": chosen,
            "corrupt_lines_count": corrupt_count,
            "history_size": len(entries),
        }
    finally:
        try:
            if locked:
                _lock_fd(fd, unlock=True)
        finally:
            os.close(fd)


def record_creative_move(
    state_dir: Path,
    move_record: dict[str, Any],
    *,
    novelty_max_jaccard: float = 0.60,
    max_history: int = DEFAULT_HISTORY_CAP,
) -> dict[str, Any]:
    """Record a creative move in 0600 O_NOFOLLOW lock-safe moves.jsonl with novelty gate."""
    moves_path = Path(state_dir) / "moves.jsonl"
    signature = str(move_record.get("signature") or move_record.get("summary") or "").strip()
    if not signature:
        raise ValueError("move_record requires non-empty 'signature' or 'summary'")

    fd = _open_secure_jsonl(moves_path)
    locked = False
    try:
        _lock_fd(fd, unlock=False)
        locked = True
        entries, corrupt_count = _read_jsonl_locked(fd)
        max_sim = 0.0
        for prev in entries[-32:]:
            prev_sig = str(prev.get("signature") or prev.get("summary") or "")
            sim = jaccard_similarity(signature, prev_sig)
            if sim > max_sim:
                max_sim = sim
        novel = max_sim < novelty_max_jaccard
        if novel:
            entries.append(dict(move_record, signature=signature))
            entries = [] if max_history <= 0 else entries[-max_history:]
            _write_jsonl_locked(fd, entries)
        return {
            "ok": novel,
            "recorded": novel,
            "max_jaccard": round(max_sim, 4),
            "novelty_score": round(1.0 - max_sim, 4),
            "corrupt_lines_count": corrupt_count,
        }
    finally:
        try:
            if locked:
                _lock_fd(fd, unlock=True)
        finally:
            os.close(fd)


def _parse_color(raw: str) -> str | None:
    s = raw.strip().lower()
    if s in ("none", "transparent"):
        return s
    if s in _NAMED_COLORS:
        return _NAMED_COLORS[s]
    if s.startswith("#"):
        h = s[1:]
        if len(h) in (3, 4) and re.fullmatch(r"[0-9a-f]{3,4}", h):
            return "#" + "".join(ch * 2 for ch in h[:3])
        if len(h) in (6, 8) and re.fullmatch(r"[0-9a-f]{6,8}", h):
            return "#" + h[:6]
        return None
    m = re.fullmatch(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", s)
    if m:
        r, g, b = (min(255, int(m.group(i))) for i in (1, 2, 3))
        return f"#{r:02x}{g:02x}{b:02x}"
    return None


def _hex_to_rgb(color: str) -> tuple[int, int, int] | None:
    parsed = _parse_color(color)
    if not parsed or not parsed.startswith("#"):
        return None
    h = parsed[1:]
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rel_luminance(rgb: tuple[int, int, int]) -> float:
    def _lin(c: int) -> float:
        v = c / 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def wcag_contrast_ratio(fg_hex: str, bg_hex: str) -> float | None:
    fg = _hex_to_rgb(fg_hex)
    bg = _hex_to_rgb(bg_hex)
    if fg is None or bg is None:
        return None
    l1, l2 = _rel_luminance(fg), _rel_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _parse_float(val: str | None, default: float = 0.0) -> float:
    if not val:
        return default
    m = _FLOAT_RE.search(val)
    if not m:
        return default
    num = float(m.group(0))
    return num if math.isfinite(num) else default


def _style_prop(el: ET.Element, name: str) -> str | None:
    style = el.attrib.get("style", "")
    m = re.search(rf"(?:^|;)\s*{re.escape(name)}\s*:\s*([^;]+)", style, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return el.attrib.get(name)


def _is_hidden(el: ET.Element) -> bool:
    if (_style_prop(el, "visibility") or "").lower() == "hidden":
        return True
    if (_style_prop(el, "display") or "").lower() == "none":
        return True
    op = _style_prop(el, "opacity")
    if op is not None and _parse_float(op, 1.0) <= 0.0:
        return True
    return False


def _clamp_box(x0: float, y0: float, x1: float, y1: float, w: float, h: float) -> tuple[float, float, float, float]:
    """Clamp bbox safely to [0..w, 0..h] to prevent ring-wrap bugs."""
    return (
        max(0.0, min(w, x0)),
        max(0.0, min(h, y0)),
        max(0.0, min(w, x1)),
        max(0.0, min(h, y1)),
    )


def _boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def check_svg_legibility(
    svg_text: str,
    *,
    mode: str = "poster",
    bg_hex: str = "#0B0F17",
    safe_margin_pct: float = 5.0,
    min_text_ratio: float | None = None,
    raster_diff_fn: Callable[[str, str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Dual-scale SVG legibility, WCAG 2.2 AA contrast, edge-clip & bbox occlusion gate."""
    errors: list[str] = []
    warnings: list[str] = []
    byte_size = len(svg_text.encode("utf-8"))
    if byte_size > SVG_MAX_BYTES:
        return {
            "ok": False,
            "byte_size": byte_size,
            "errors": [f"svg_byte_budget_exceeded:{byte_size}>{SVG_MAX_BYTES}"],
            "warnings": warnings,
        }

    try:
        root = _safe_parse_svg(svg_text)
    except ET.ParseError as exc:
        return {"ok": False, "errors": [f"svg_parse_error:{exc}"], "warnings": warnings, "byte_size": byte_size}

    vb_raw = root.attrib.get("viewBox", "")
    parts = [p for p in re.split(r"[\s,]+", vb_raw.strip()) if p]
    if len(parts) == 4:
        try:
            vx, vy, vw, vh = (float(p) for p in parts)
        except ValueError:
            return {"ok": False, "errors": ["invalid_viewbox_dimensions"], "warnings": warnings, "byte_size": byte_size}
    elif parts:
        return {"ok": False, "errors": ["invalid_viewbox_dimensions"], "warnings": warnings, "byte_size": byte_size}
    else:
        vx, vy = 0.0, 0.0
        vw = _parse_float(root.attrib.get("width"), 400.0)
        vh = _parse_float(root.attrib.get("height"), 600.0)
        warnings.append("missing_viewbox")

    if not all(math.isfinite(v) for v in (vx, vy, vw, vh)) or vw <= 0 or vh <= 0:
        return {"ok": False, "errors": ["invalid_viewbox_dimensions"], "warnings": warnings, "byte_size": byte_size}

    has_title = any(_strip_ns(el.tag) == "title" and (el.text or "").strip() for el in root.iter())
    has_desc = any(_strip_ns(el.tag) == "desc" and (el.text or "").strip() for el in root.iter())
    if not has_title:
        warnings.append("missing_title")
    if not has_desc:
        warnings.append("missing_desc")

    margin_x = vw * (safe_margin_pct / 100.0)
    margin_y = vh * (safe_margin_pct / 100.0)
    eff_min_ratio = min_text_ratio if min_text_ratio is not None else (0.6 if mode == "ui" else 1.0)
    min_font_for_64 = (vw / 64.0) * 4.5 * eff_min_ratio

    skip_tags = {"defs", "pattern", "clipPath", "mask"}
    visible_items: list[tuple[int, ET.Element, float, float, str]] = []

    def _collect(el: ET.Element, tx: float, ty: float, inh_fill: str, skip: bool) -> None:
        tag = _strip_ns(el.tag)
        if skip or tag in skip_tags or _is_hidden(el):
            return
        t_attr = el.attrib.get("transform", "")
        tm = _TRANSLATE_RE.search(t_attr)
        dx = float(tm.group(1)) if tm else 0.0
        dy = float(tm.group(2)) if (tm and tm.group(2) is not None) else 0.0
        fill = _style_prop(el, "fill") or inh_fill
        visible_items.append((len(visible_items), el, tx + dx, ty + dy, fill))
        for child in el:
            _collect(child, tx + dx, ty + dy, fill, False)

    _collect(root, 0.0, 0.0, "#FFFFFF", False)

    text_boxes: list[tuple[int, str, tuple[float, float, float, float]]] = []
    path_count = 0
    edge_clips: list[str] = []
    contrast_failures: list[dict[str, Any]] = []
    small_icon_warnings: list[str] = []
    occlusion_hits: list[dict[str, Any]] = []

    for idx, el, tx, ty, inh_fill in visible_items:
        tag = _strip_ns(el.tag)
        if tag == "path":
            path_count += 1
        elif tag == "text":
            txt = "".join(el.itertext()).strip()
            x = _parse_float(el.attrib.get("x"), vx + vw / 2) + tx
            y = _parse_float(el.attrib.get("y"), vy + vh / 2) + ty
            fs = _parse_float(_style_prop(el, "font-size"), 16.0)
            est_w = max(fs * 0.6 * max(len(txt), 1), fs)
            anchor = (_style_prop(el, "text-anchor") or "start").lower()
            x0 = (x - est_w / 2) if anchor == "middle" else ((x - est_w) if anchor == "end" else x)
            rel_x0, rel_y0 = x0 - vx, y - vy - fs
            box = _clamp_box(rel_x0, rel_y0, rel_x0 + est_w, y - vy + fs * 0.25, vw, vh)
            text_boxes.append((idx, txt, box))

            if (
                rel_x0 < margin_x
                or rel_y0 < margin_y
                or (rel_x0 + est_w) > (vw - margin_x)
                or (y - vy + fs * 0.25) > (vh - margin_y)
            ):
                edge_clips.append(txt[:24] or f"text@{idx}")

            fg_parsed = _parse_color(inh_fill)
            if fg_parsed and fg_parsed.startswith("#"):
                ratio = wcag_contrast_ratio(fg_parsed, bg_hex)
                req = 3.0 if fs >= 24.0 else 4.5
                if ratio is not None and ratio < req:
                    contrast_failures.append({"text": txt[:24], "ratio": round(ratio, 2), "required": req})

            if fs < min_font_for_64:
                small_icon_warnings.append(txt[:24] or f"text@{idx}")

    for t_idx, txt, t_box in text_boxes:
        for s_idx, el, tx, ty, inh_fill in visible_items[t_idx + 1 :]:
            fill_parsed = _parse_color(inh_fill)
            if fill_parsed in ("none", "transparent"):
                continue
            tag = _strip_ns(el.tag)
            if tag == "rect":
                sx = _parse_float(el.attrib.get("x"), 0.0) + tx - vx
                sy = _parse_float(el.attrib.get("y"), 0.0) + ty - vy
                sw = _parse_float(el.attrib.get("width"), 0.0)
                sh = _parse_float(el.attrib.get("height"), 0.0)
                if _boxes_overlap(t_box, _clamp_box(sx, sy, sx + sw, sy + sh, vw, vh)):
                    occlusion_hits.append({"text": txt[:24], "occluder": tag, "order_idx": s_idx})
            elif tag == "circle":
                cx = _parse_float(el.attrib.get("cx"), 0.0) + tx - vx
                cy = _parse_float(el.attrib.get("cy"), 0.0) + ty - vy
                r = _parse_float(el.attrib.get("r"), 0.0)
                if _boxes_overlap(t_box, _clamp_box(cx - r, cy - r, cx + r, cy + r, vw, vh)):
                    occlusion_hits.append({"text": txt[:24], "occluder": tag, "order_idx": s_idx})

    if not text_boxes and path_count >= 12:
        warnings.append("possible_outlined_text_paths")

    if edge_clips:
        errors.append(f"edge_clip:{len(edge_clips)}")
    if contrast_failures:
        errors.append(f"wcag_contrast_fail:{len(contrast_failures)}")
    if occlusion_hits:
        errors.append(f"text_occluded:{len(occlusion_hits)}")
    if small_icon_warnings:
        warnings.append(f"below_icon_scale_threshold:{len(small_icon_warnings)}")

    dual_pass_result: dict[str, Any] | None = None
    if raster_diff_fn is not None:
        base_root = _safe_parse_svg(svg_text)
        for parent in list(base_root.iter()):
            for child in list(parent):
                if _strip_ns(child.tag) == "text":
                    parent.remove(child)
        base_svg = ET.tostring(base_root, encoding="unicode")
        dual_pass_result = raster_diff_fn(base_svg, svg_text)
        if not isinstance(dual_pass_result, dict) or not dual_pass_result.get("ok", False):
            errors.append("dual_pass_occlusion_fail")

    return {
        "ok": len(errors) == 0,
        "byte_size": byte_size,
        "has_title": has_title,
        "has_desc": has_desc,
        "mode": mode,
        "min_text_ratio": eff_min_ratio,
        "edge_clips": edge_clips,
        "contrast_failures": contrast_failures,
        "occlusion_hits": occlusion_hits,
        "dual_pass_render_count": 2 if raster_diff_fn is not None else 0,
        "dual_pass_result": dual_pass_result,
        "errors": errors,
        "warnings": warnings,
    }


def _is_plain_number(raw: str) -> bool:
    return bool(re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", raw.strip()))


def roughen_svg_handmade(
    svg_text: str,
    *,
    method: str,
    seed: int | None = None,
    jitter: float = 1.4,
) -> tuple[int, str, dict[str, Any]]:
    """Opt-in hand-crafted SVG perturbation; fails closed on caliber-v1 brand marks."""
    if method not in HANDMADE_METHODS:
        return EXIT_FAIL, svg_text, {"blocked": True, "reason": f"unsupported_method:{method}"}
    if not math.isfinite(jitter) or jitter < 0:
        return EXIT_FAIL, svg_text, {"blocked": True, "reason": "invalid_jitter"}
    if len(svg_text.encode("utf-8")) > SVG_MAX_BYTES:
        return EXIT_FAIL, svg_text, {"blocked": True, "reason": "svg_byte_budget_exceeded"}
    if has_locked_brand_marker(svg_text):
        return EXIT_BRAND_PROTECTED, svg_text, {"blocked": True, "reason": "brand_mark_immutable"}

    try:
        root = _safe_parse_svg(svg_text)
    except ET.ParseError as exc:
        return EXIT_FAIL, svg_text, {"blocked": True, "reason": f"svg_parse_error:{exc}"}

    rng: Any = secrets.SystemRandom() if seed is None else random.Random(seed)
    skip_tags = {"defs", "pattern", "clipPath", "mask"}
    perturbed = 0

    def _walk(el: ET.Element, in_skip: bool) -> None:
        nonlocal perturbed
        tag = _strip_ns(el.tag)
        now_skip = in_skip or (tag in skip_tags)
        if not now_skip:
            if tag == "line":
                changed = False
                for attr in ("x1", "y1", "x2", "y2"):
                    if attr in el.attrib and _is_plain_number(el.attrib[attr]):
                        el.attrib[attr] = f"{float(el.attrib[attr]) + rng.uniform(-jitter, jitter):.2f}"
                        changed = True
                if changed:
                    perturbed += 1
            elif tag == "rect":
                changed = False
                for attr in ("x", "y"):
                    if attr in el.attrib and _is_plain_number(el.attrib[attr]):
                        el.attrib[attr] = f"{float(el.attrib[attr]) + rng.uniform(-jitter, jitter):.2f}"
                        changed = True
                if changed:
                    perturbed += 1
            elif tag == "polyline" and "points" in el.attrib:
                pts = re.findall(r"(-?\d+(?:\.\d+)?)[,\s]+(-?\d+(?:\.\d+)?)", el.attrib["points"])
                if pts:
                    el.attrib["points"] = " ".join(
                        f"{float(x) + rng.uniform(-jitter, jitter):.2f},{float(y) + rng.uniform(-jitter, jitter):.2f}"
                        for x, y in pts
                    )
                    perturbed += 1
        for child in el:
            _walk(child, now_skip)

    _walk(root, False)
    return EXIT_OK, ET.tostring(root, encoding="unicode"), {"blocked": False, "method": method, "perturbed": perturbed}


PROSE_TELL_RULES: tuple[tuple[str, str], ...] = (
    ("closing_redo_offer", r"\b(let me know if you'?d like|want me to tweak|feel free to ask)\b"),
    ("unasked_bold_header", r"\*\*[A-Z][^*]{2,40}:\*\*"),
    ("hype_question", r"\bready to (take|unlock|transform|elevate)\b[^?]*\?"),
    ("exclamation_cta", r"\b(let'?s dive in|try it today|don'?t miss out|get started now)!(?=\s|$)"),
    ("habitual_triad", r"\b\w+(?:\s+\w+)?,\s+\w+(?:\s+\w+)?,\s+and\s+\w+(?:\s+\w+)?\b"),
    ("bow_tying_conclusion", r"\b(ultimately|in conclusion|all in all|at the end of the day)\b"),
    ("hollow_intensifier", r"\b(game-changer|seamless|elevate|delve|tapestry|beacon)\b"),
    ("false_dichotomy", r"\bnot just\s+[^,.]{2,40},\s*(?:it'?s|but)\b"),
    ("mirrored_pair", r"\bit\s+isn'?t\s+[^;]{2,40};\s*it'?s\b"),
    ("meta_preamble", r"^(sure!|certainly!|here is (?:a|an|the)\b)"),
)


def lint_prose_defaults(text: str) -> dict[str, Any]:
    """Detect the 11 default AI prose tells (10 lexical/structural + cadence CV < 0.18)."""
    hits: dict[str, int] = {}
    for name, pat in PROSE_TELL_RULES:
        flags = re.IGNORECASE | (re.MULTILINE if name == "meta_preamble" else 0)
        count = len(re.findall(pat, text, flags))
        if count:
            hits[name] = count

    sentences = [s.strip() for s in re.split(r"[.!?]+(?=\s+[A-Z]|\s*$)", text) if len(s.strip().split()) >= 2]
    cv: float | None = None
    if len(sentences) >= 4:
        lengths = [len(s.split()) for s in sentences]
        mean = statistics.mean(lengths)
        if mean > 0:
            cv = statistics.pstdev(lengths) / mean
            if cv < 0.18:
                hits["uniform_sentence_cadence"] = 1

    return {
        "ok": len(hits) == 0,
        "tell_count": sum(hits.values()),
        "tells": hits,
        "sentence_length_cv": round(cv, 4) if cv is not None else None,
    }


def _strip_markdown_fences(markdown_text: str) -> str:
    kept: list[str] = []
    fchar: str | None = None
    flen = 0
    for line in markdown_text.splitlines():
        m = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if m:
            tok = m.group(1)
            if fchar is None:
                if tok[0] == "`" and "`" in line[m.end() :]:
                    kept.append(line)
                    continue
                fchar, flen = tok[0], len(tok)
                continue
            stripped = line.strip()
            if tok[0] == fchar and len(tok) >= flen and stripped == tok[0] * len(stripped):
                fchar, flen = None, 0
                continue
        if fchar is None:
            kept.append(line)
    return "\n".join(kept)


def lint_rulebook_self_obedience(markdown_text: str) -> dict[str, Any]:
    """Verify an anti-slop Markdown rule card does not commit its own banned prose tells."""
    cleaned = _strip_markdown_fences(markdown_text)
    cleaned = re.sub(r"`[^`]+`", "", cleaned)
    prose = lint_prose_defaults(cleaned)
    return {
        "ok": prose["ok"],
        "violations": prose["tells"],
        "sentence_length_cv": prose["sentence_length_cv"],
    }


def _read_text_nofollow(path: Path, max_bytes: int = SVG_MAX_BYTES) -> str:
    if _is_link_or_junction(path):
        raise PermissionError(f"symlink rejected: {path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(str(path), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PermissionError(f"not a regular file: {path}")
        if st.st_size > max_bytes:
            raise ValueError(f"file exceeds max_bytes ({st.st_size} > {max_bytes})")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"file exceeds max_bytes ({max_bytes})")
            chunks.append(chunk)
        return b"".join(chunks).decode("utf-8")
    finally:
        os.close(fd)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Clean-room creative divergence & anti-slop QC gate.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_chk = sub.add_parser("check-svg")
    p_chk.add_argument("svg")
    p_chk.add_argument("--mode", choices=("poster", "ui"), default="poster")
    p_rgh = sub.add_parser("roughen")
    p_rgh.add_argument("svg")
    p_rgh.add_argument("--method", required=True, choices=sorted(HANDMADE_METHODS))
    p_rgh.add_argument("--seed", type=int, default=None)
    p_prs = sub.add_parser("lint-prose")
    p_prs.add_argument("file")
    try:
        ns = ap.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else EXIT_BRAND_PROTECTED
    try:
        if ns.cmd == "check-svg":
            res = check_svg_legibility(_read_text_nofollow(Path(ns.svg)), mode=ns.mode)
            print(json.dumps(res, sort_keys=True))
            return EXIT_OK if res["ok"] else EXIT_FAIL
        if ns.cmd == "roughen":
            rc, out, meta = roughen_svg_handmade(_read_text_nofollow(Path(ns.svg)), method=ns.method, seed=ns.seed)
            if rc == EXIT_OK:
                sys.stdout.write(out)
            else:
                print(json.dumps(meta, sort_keys=True), file=sys.stderr)
            return rc
        if ns.cmd == "lint-prose":
            res = lint_rulebook_self_obedience(_read_text_nofollow(Path(ns.file), max_bytes=1024 * 1024))
            print(json.dumps(res, sort_keys=True))
            return EXIT_OK if res["ok"] else EXIT_FAIL
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True), file=sys.stderr)
        return EXIT_BRAND_PROTECTED
    return EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
