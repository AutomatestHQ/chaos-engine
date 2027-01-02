"""Clean-room 36 kinetic text effect (TX01..TX36) governor, W3C alreq-gap Arabic lock & SPDX firewall."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
import unicodedata

EFFECTS: dict[str, tuple[str, str, bool, bool, bool]] = {
    # id: (name, category, splits_dom, uses_stroke, approval_forbidden)
    "TX01": ("Roll Over", "pointer_physics", True, False, True),
    "TX02": ("AI Stream", "stream_and_scroll", False, False, False),
    "TX03": ("Dock", "pointer_physics", True, False, False),
    "TX04": ("Autocorrect", "editorial_annotation", False, False, True),
    "TX05": ("Word Wheel", "reveal", False, False, True),
    "TX06": ("To Tag", "state_feedback", False, False, False),
    "TX07": ("Underline", "editorial_annotation", False, False, False),
    "TX08": ("Magnetic", "pointer_physics", True, False, True),
    "TX09": ("Unmask", "reveal", False, False, False),
    "TX10": ("Tab Slide", "state_feedback", False, False, False),
    "TX11": ("Width Wave", "variable_font", True, False, False),
    "TX12": ("Circle It", "editorial_annotation", False, False, False),
    "TX13": ("Repel", "pointer_physics", True, False, True),
    "TX14": ("Soft Reveal", "reveal", False, False, False),
    "TX15": ("Reflow", "variable_font", False, False, False),
    "TX16": ("Brackets", "editorial_annotation", False, False, False),
    "TX17": ("Copied", "state_feedback", False, False, True),
    "TX18": ("Slices", "reveal", False, False, False),
    "TX19": ("Case Shift", "variable_font", True, False, True),
    "TX20": ("Resize", "pointer_physics", False, False, False),
    "TX21": ("Typing Dots", "state_feedback", False, False, False),
    "TX22": ("Compare", "editorial_annotation", False, True, False),
    "TX23": ("Focus", "editorial_annotation", False, False, False),
    "TX24": ("Cursor Trail", "pointer_physics", True, False, True),
    "TX25": ("Find", "state_feedback", False, False, False),
    "TX26": ("On a Path", "stream_and_scroll", False, False, False),
    "TX27": ("Edits", "editorial_annotation", False, False, True),
    "TX28": ("Hover Fill", "pointer_physics", False, False, False),
    "TX29": ("Voice", "variable_font", True, False, False),
    "TX30": ("Open Up", "reveal", False, False, False),
    "TX31": ("Lean", "variable_font", False, False, False),
    "TX32": ("Skeleton", "state_feedback", False, False, False),
    "TX33": ("Ripple", "pointer_physics", True, False, True),
    "TX34": ("Expand", "variable_font", False, False, False),
    "TX35": ("Repeat", "stream_and_scroll", False, True, False),
    "TX36": ("Scroll Fill", "stream_and_scroll", False, False, False),
}
ALLOWED_SPDX = frozenset({"MIT", "Apache-2.0", "PUBLIC_SPEC"})
BLOCKED_SPDX = frozenset({
    "ALL_RIGHTS_RESERVED_SPECIMEN",
    "GPL-3.0-or-later",
    "GPL-3.0",
    "PROPRIETARY_PAID",
    "CC-BY-4.0",
    "UNVERIFIED_LICENSE",
})
GPU_PROPS = frozenset({"transform", "opacity", "clip-path", "filter", "stroke-dashoffset"})
CLS_RESERVE_IDS = frozenset({"TX05", "TX11", "TX17", "TX19", "TX30", "TX32", "TX34"})
BRAND_TITLE_CASE = (
    "Automatest",
    "SHAFT Engine",
    "SHAFT",
    "Chaos Engine",
    "Chaos Control",
    "Chaos Terminal",
    "Chaos Cut",
    "Chaos Hub",
    "Chaos VR",
    "One More Game",
)
CURSIVE_RANGES = ((0x0600, 0x06FF), (0x0700, 0x074F), (0x0750, 0x077F), (0x08A0, 0x08FF), (0xFB50, 0xFEFF))
ZWJ, ZWNJ, VS16 = "\u200d", "\u200c", "\ufe0f"


@dataclass(frozen=True)
class ScriptPolicy:
    has_cursive: bool
    split_mode: str
    letter_spacing_em: float
    allow_text_stroke: bool
    allow_overlap_translucent: bool


@dataclass(frozen=True)
class GovernedEffect:
    effect_id: str
    name: str
    category: str
    duration_ms: int
    flash_hz: float
    inline_grid_reserve: bool
    cls: float
    aria_live_ms: int


def verify_spdx_provenance(spdx: str, copied_lines: int = 0) -> bool:
    if copied_lines != 0:
        raise ValueError("CLEAN_ROOM_COPIED_LINES_FORBIDDEN")
    if spdx in BLOCKED_SPDX or spdx not in ALLOWED_SPDX:
        raise ValueError(f"LICENSE_BLOCKED:{spdx}")
    return True


def is_cursive_char(ch: str) -> bool:
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in CURSIVE_RANGES)


def cluster_graphemes(text: str) -> list[str]:
    """UAX #29 combining-mark, VS16, ZWNJ, and ZWJ grapheme clusterer."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        buf = text[i]
        i += 1
        while i < n:
            c = text[i]
            if c in (ZWJ, ZWNJ, VS16) or unicodedata.combining(c) or unicodedata.category(c) in ("Mn", "Mc", "Me"):
                buf += c
                i += 1
                if c == ZWJ and i < n:
                    buf += text[i]
                    i += 1
            else:
                break
        out.append(buf)
    return out


def script_policy_for_text(text: str, effect_id: str = "TX01") -> ScriptPolicy:
    if any(is_cursive_char(c) for c in text):
        if effect_id in ("TX22", "TX35"):
            # W3C alreq-gap: -webkit-text-stroke severs Arabic cursive joins across Gecko/Blink/WebKit.
            return ScriptPolicy(True, "word_or_run", 0.0, False, False)
        return ScriptPolicy(True, "word_or_run", 0.0, False, False)
    return ScriptPolicy(False, "grapheme", 0.02, True, True)


def validate_case_shift(text: str, effect_id: str) -> str:
    if effect_id != "TX19":
        return text
    for brand in BRAND_TITLE_CASE:
        for match in re.finditer(rf"\b{re.escape(brand)}\b", text, re.IGNORECASE):
            if match.group(0) != brand:
                raise ValueError(f"BRAND_CASE_IMMUTABLE:{brand}")
    return text


def validate_split_dom_sr_only(has_sr_only_sibling: bool, visual_tree_aria_hidden: bool) -> bool:
    """Enforces .sr-only canonical text + aria-hidden='true' on split visual spans."""
    return bool(has_sr_only_sibling and visual_tree_aria_hidden)


def coalesce_ai_stream(tokens: list[tuple[int, str]], min_interval_ms: int = 400) -> list[str]:
    if min_interval_ms < 400:
        raise ValueError("ARIA_LIVE_INTERVAL_TOO_FAST")
    if not tokens:
        return []
    chunks: list[str] = []
    buf, last_ts = "", tokens[0][0]
    for ts, tok in tokens:
        if buf and ts - last_ts >= min_interval_ms:
            chunks.append(buf)
            buf, last_ts = tok, ts
        else:
            buf += tok
    if buf:
        chunks.append(buf)
    return chunks


def govern_effect(
    effect_id: str,
    *,
    spdx: str = "PUBLIC_SPEC",
    copied_lines: int = 0,
    props: tuple[str, ...] = ("transform", "opacity"),
    flash_hz: float = 0.0,
    reduced_motion: bool = False,
    duration_ms: int = 220,
) -> GovernedEffect:
    if effect_id not in EFFECTS:
        raise KeyError(f"UNKNOWN_EFFECT:{effect_id}")
    if not math.isfinite(flash_hz):
        raise ValueError("NON_FINITE_FLASH_HZ")
    verify_spdx_provenance(spdx, copied_lines)
    bad = [p for p in props if p not in GPU_PROPS]
    if bad:
        raise ValueError(f"NON_GPU_PROPERTY:{bad[0]}")
    name, cat, _, _, _ = EFFECTS[effect_id]
    return GovernedEffect(
        effect_id=effect_id,
        name=name,
        category=cat,
        duration_ms=0 if reduced_motion else max(0, duration_ms),
        flash_hz=min(max(flash_hz, 0.0), 3.0),
        inline_grid_reserve=effect_id in CLS_RESERVE_IDS,
        cls=0.0,
        aria_live_ms=400 if effect_id == "TX02" else 0,
    )
