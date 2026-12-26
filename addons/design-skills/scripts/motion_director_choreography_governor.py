"""Clean-room Motion-Director pre-code decision compiler, WCAG 2.3.3 mode inverter, and toolchain firewall.

Provenance: Clean-room architectural synthesis inspired by public motion-direction concepts
in LottieFiles/motion-design-skill (MIT, commit d77a9fc) and W3C WCAG 2.3.3 / CSS Containment specs.
Zero upstream source lines copied. Zero network calls.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Any

MAX_GLOBAL_STAGGER_MS = 500
MAX_SIMULTANEOUS_ACTIVE_ELEMENTS = 3
MAX_SCREEN_TRAVEL_RATIO = 1.0 / 3.0
REDUCED_MOTION_MAX_CROSSFADE_MS = 120
MIN_ENTER_TO_EXIT_RATIO = 1.30

GPU_COMPOSITED_PROPERTIES = frozenset({"transform", "opacity"})
SAFE_NON_SPATIAL_PROPERTIES = frozenset({"opacity", "color", "background-color", "border-color"})
LAYOUT_THRASH_PROPERTIES = frozenset(
    {"top", "left", "right", "bottom", "width", "height", "margin", "padding", "border-width"}
)

PERSONALITY_ARCHETYPES: dict[str, dict[str, Any]] = {
    "Playful": {
        "duration_ms": (150, 300),
        "easing": "cubic-bezier(0.175, 0.885, 0.32, 1.275)",
        "max_overshoot": 0.20,
    },
    "Premium": {
        "duration_ms": (350, 600),
        "easing": "cubic-bezier(0.4, 0.0, 0.2, 1.0)",
        "max_overshoot": 0.0,
    },
    "Corporate": {
        "duration_ms": (200, 400),
        "easing": "cubic-bezier(0.2, 0.0, 0.0, 1.0)",
        "max_overshoot": 0.03,
    },
    "Energetic": {
        "duration_ms": (100, 250),
        "easing": "cubic-bezier(0.16, 1.0, 0.3, 1.0)",
        "max_overshoot": 0.30,
    },
    "Caliber-Authority": {
        "duration_ms": (140, 420),
        "easing": "cubic-bezier(0.22, 1.0, 0.36, 1.0)",
        "max_overshoot": 0.0,
    },
    "Caliber-Playful": {
        "duration_ms": (140, 320),
        "easing": "cubic-bezier(0.22, 1.02, 0.36, 1.0)",
        "max_overshoot": 0.02,
    },
    "OMG-Arcade": {
        "duration_ms": (120, 260),
        "easing": "cubic-bezier(0.16, 1.0, 0.3, 1.0)",
        "max_overshoot": 0.12,
    },
}

DURATION_TIERS_MS: dict[str, tuple[int, int]] = {
    "micro": (80, 150),
    "standard": (180, 280),
    "macro": (300, 450),
}

DIRECTIONAL_EASING_FAMILIES: dict[str, str] = {
    "entrance": "decelerate",
    "exit": "accelerate",
    "onscreen": "in_out",
    "ambient": "sine",
    "error_shake": "crisp_stop_zero_overshoot",
}


@dataclass(frozen=True)
class MotionBrief:
    emotion: str
    personality: str
    state_kind: str
    animated_properties: tuple[str, ...]
    enter_duration_ms: int
    exit_duration_ms: int
    easing_family: str
    easing_curve: str
    overshoot_ratio: float
    hero_id: str
    motion_layers: tuple[str, ...]
    secondary_delay_ms: int
    ambient_counter_velocity_ratio: float
    travel_viewport_ratio: float
    max_simultaneous_active: int
    stagger_per_item_ms: int
    total_stagger_ms: int
    reduced_motion_applied: bool
    clear_transform_on_settle: bool


def _require_non_bool_int(value: Any, name: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def _require_non_bool_finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0.0:
        raise ValueError(f"{name} must be finite and >= 0")
    return float(value)


def _distance_multiplier(distance_px: float) -> float:
    if distance_px <= 100.0:
        return 1.0
    if distance_px <= 200.0:
        return 1.3
    return 1.6


def compile_motion_brief(
    *,
    emotion: str,
    personality: str,
    state_kind: str,
    properties: list[str] | tuple[str, ...],
    tier: str = "standard",
    distance_px: float = 100.0,
    hero_id: str = "hero-primary",
    scene_element_count: int = 3,
    requested_stagger_ms: int = 50,
    travel_viewport_ratio: float = 0.18,
    reduced_motion: bool = False,
) -> MotionBrief:
    """Compile an 8-step Motion-Director brief with WCAG 2.3.3 reduced-motion inversion."""
    if not emotion or not emotion.strip():
        raise ValueError("emotion must be non-empty")
    if personality not in PERSONALITY_ARCHETYPES:
        raise ValueError(f"Unsupported personality archetype: {personality!r}")
    if state_kind not in DIRECTIONAL_EASING_FAMILIES:
        raise ValueError(f"Unsupported state_kind: {state_kind!r}")
    if tier not in DURATION_TIERS_MS:
        raise ValueError(f"Unsupported duration tier: {tier!r}")
    scene_element_count = _require_non_bool_int(scene_element_count, "scene_element_count", 1)
    requested_stagger_ms = _require_non_bool_int(requested_stagger_ms, "requested_stagger_ms", 0)
    distance_px = _require_non_bool_finite(distance_px, "distance_px")
    travel_viewport_ratio = _require_non_bool_finite(travel_viewport_ratio, "travel_viewport_ratio")
    if not properties:
        raise ValueError("properties must contain 1 or 2 target properties")

    norm_props = tuple(dict.fromkeys(p.strip().lower() for p in properties if p.strip()))
    if not norm_props:
        raise ValueError("properties must contain 1 or 2 non-blank target properties")
    for prop in norm_props:
        if prop in LAYOUT_THRASH_PROPERTIES:
            raise ValueError(f"NON_COMPOSITED_LAYOUT_THRASH: {prop!r} triggers layout recalculation")
    if len(norm_props) > 2:
        raise ValueError("SIMPLICITY_THRESHOLD_EXCEEDED: animate at most 2 properties per element")

    archetype = PERSONALITY_ARCHETYPES[personality]

    if reduced_motion:
        safe_props = tuple(p for p in norm_props if p in SAFE_NON_SPATIAL_PROPERTIES) or ("opacity",)
        enter_ms = min(REDUCED_MOTION_MAX_CROSSFADE_MS, DURATION_TIERS_MS["micro"][1])
        exit_ms = max(60, int(round(enter_ms / 1.35)))
        active_cap = min(MAX_SIMULTANEOUS_ACTIVE_ELEMENTS, max(1, scene_element_count // 3 or 1))
        return MotionBrief(
            emotion=emotion.strip().lower(),
            personality=personality,
            state_kind=state_kind,
            animated_properties=safe_props,
            enter_duration_ms=enter_ms,
            exit_duration_ms=exit_ms,
            easing_family="reduced_motion_crossfade",
            easing_curve="cubic-bezier(0.2, 0.0, 0.0, 1.0)",
            overshoot_ratio=0.0,
            hero_id=hero_id,
            motion_layers=("primary",),
            secondary_delay_ms=0,
            ambient_counter_velocity_ratio=0.0,
            travel_viewport_ratio=0.0,
            max_simultaneous_active=active_cap,
            stagger_per_item_ms=0,
            total_stagger_ms=0,
            reduced_motion_applied=True,
            clear_transform_on_settle=True,
        )

    if state_kind in ("entrance", "exit") and norm_props == ("opacity",):
        raise ValueError("OPACITY_ONLY_MAJOR_STATE_CHANGE: combine opacity with transform when reduced_motion is False")
    for prop in norm_props:
        if prop not in GPU_COMPOSITED_PROPERTIES and prop not in SAFE_NON_SPATIAL_PROPERTIES:
            raise ValueError(f"Unsupported animated property: {prop!r}")
    if travel_viewport_ratio > MAX_SCREEN_TRAVEL_RATIO + 1e-9:
        raise ValueError("ONE_THIRD_SCREEN_DISTANCE_EXCEEDED: split >1/3 viewport travel with an intermediate keyframe")

    low_ms, high_ms = DURATION_TIERS_MS[tier]
    base_ms = (low_ms + high_ms) // 2
    scaled_enter_ms = int(round(base_ms * _distance_multiplier(distance_px)))
    arch_min, arch_max = archetype["duration_ms"]
    enter_ms = max(min(scaled_enter_ms, max(high_ms, arch_max)), min(low_ms, arch_min))
    exit_ms = int(round(enter_ms / 1.35))
    if enter_ms / max(1, exit_ms) < MIN_ENTER_TO_EXIT_RATIO:
        exit_ms = int(enter_ms / MIN_ENTER_TO_EXIT_RATIO)

    overshoot = 0.0 if state_kind == "error_shake" else float(archetype["max_overshoot"])
    if scene_element_count >= 3:
        active_cap = min(MAX_SIMULTANEOUS_ACTIVE_ELEMENTS, max(1, scene_element_count // 3))
    else:
        active_cap = scene_element_count

    steps = max(0, scene_element_count - 1)
    stagger_item = requested_stagger_ms
    if steps > 0 and steps * stagger_item > MAX_GLOBAL_STAGGER_MS:
        stagger_item = MAX_GLOBAL_STAGGER_MS // steps
    total_stagger = steps * stagger_item

    return MotionBrief(
        emotion=emotion.strip().lower(),
        personality=personality,
        state_kind=state_kind,
        animated_properties=norm_props,
        enter_duration_ms=enter_ms,
        exit_duration_ms=exit_ms,
        easing_family=DIRECTIONAL_EASING_FAMILIES[state_kind],
        easing_curve=str(archetype["easing"]),
        overshoot_ratio=overshoot,
        hero_id=hero_id,
        motion_layers=("primary", "secondary", "ambient"),
        secondary_delay_ms=70,
        ambient_counter_velocity_ratio=-0.25,
        travel_viewport_ratio=round(travel_viewport_ratio, 4),
        max_simultaneous_active=active_cap,
        stagger_per_item_ms=stagger_item,
        total_stagger_ms=total_stagger,
        reduced_motion_applied=False,
        clear_transform_on_settle=True,
    )


_FILL_MODE_RE = re.compile(r"(?<![-\w])(?:forwards|both)(?![-\w])", re.IGNORECASE)
_Z_LEN = r"0(?:\.0+)?(?:px|%|em|rem|vh|vw|vmin|vmax)?"
_Z_ANG = r"0(?:\.0+)?(?:deg|rad|grad|turn)?"
_Z_NUM = r"0(?:\.0+)?"
_ONE = r"1(?:\.0+)?"
_IDENTITY_TRANSFORM_VAL_RE = re.compile(
    rf"(?:"
    rf"translate[XYZ]?\(\s*{_Z_LEN}\s*\)"
    rf"|translate\(\s*{_Z_LEN}\s*,\s*{_Z_LEN}\s*\)"
    rf"|translate3d\(\s*{_Z_LEN}\s*,\s*{_Z_LEN}\s*,\s*{_Z_LEN}\s*\)"
    rf"|scale[XYZ]?\(\s*{_ONE}\s*\)"
    rf"|scale\(\s*{_ONE}\s*,\s*{_ONE}\s*\)"
    rf"|scale3d\(\s*{_ONE}\s*,\s*{_ONE}\s*,\s*{_ONE}\s*\)"
    rf"|rotate[XYZ]?\(\s*{_Z_ANG}\s*\)"
    rf"|skew[XY]?\(\s*{_Z_ANG}\s*\)"
    rf"|skew\(\s*{_Z_ANG}\s*,\s*{_Z_ANG}\s*\)"
    rf"|matrix\(\s*{_ONE}\s*,\s*{_Z_NUM}\s*,\s*{_Z_NUM}\s*,\s*{_ONE}\s*,\s*{_Z_NUM}\s*,\s*{_Z_NUM}\s*\)"
    rf"|matrix3d\(\s*{_ONE}\s*,\s*{_Z_NUM}\s*,\s*{_Z_NUM}\s*,\s*{_Z_NUM}\s*,\s*{_Z_NUM}\s*,\s*{_ONE}\s*,\s*{_Z_NUM}\s*,\s*{_Z_NUM}\s*,\s*{_Z_NUM}\s*,\s*{_Z_NUM}\s*,\s*{_ONE}\s*,\s*{_Z_NUM}\s*,\s*{_Z_NUM}\s*,\s*{_Z_NUM}\s*,\s*{_Z_NUM}\s*,\s*{_ONE}\s*\)"
    rf")",
    re.IGNORECASE,
)
_STANDALONE_TRANSLATE_RE = re.compile(rf"^{_Z_LEN}(?:\s+{_Z_LEN}){{0,2}}$", re.IGNORECASE)
_STANDALONE_SCALE_RE = re.compile(rf"^{_ONE}(?:\s+{_ONE}){{0,2}}$", re.IGNORECASE)
_STANDALONE_ROTATE_RE = re.compile(rf"^{_Z_ANG}$", re.IGNORECASE)
_IMPORTANT_RE = re.compile(r"!\s*important\s*$", re.IGNORECASE)


def _strip_css_comments(css_text: str) -> str:
    """Single-pass O(N) CSS comment stripper preserving quoted strings."""
    out: list[str] = []
    i = 0
    n = len(css_text)
    quote: str | None = None
    while i < n:
        ch = css_text[i]
        if quote is not None:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(css_text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and css_text[i + 1] == "*":
            end = css_text.find("*/", i + 2)
            if end == -1:
                break
            i = end + 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _parse_css_rules(css_text: str) -> list[tuple[int, str, str, tuple[str, ...]]]:
    """Single-pass O(N) brace parser returning (order, selector, decl_body, at_context)."""
    cleaned = _strip_css_comments(css_text)
    rules: list[tuple[int, str, str, tuple[str, ...]]] = []
    stack: list[tuple[str, list[str]]] = []
    buf: list[str] = []
    quote: str | None = None
    order = 0
    i = 0
    n = len(cleaned)
    while i < n:
        ch = cleaned[i]
        if quote is not None:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(cleaned[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch == "{":
            header = "".join(buf).strip()
            buf.clear()
            stack.append((header, []))
        elif ch == "}":
            tail = "".join(buf).strip()
            buf.clear()
            if stack:
                header, chunks = stack.pop()
                if tail:
                    chunks.append(tail)
                at_ctx = tuple(h for h, _ in stack if h.startswith("@"))
                body = ";".join(chunks)
                if stack and stack[-1][0].lower().startswith("@keyframes") and body:
                    stack[-1][1].append(body)
                if header and not header.startswith("@"):
                    rules.append((order, header, body, at_ctx))
                    order += 1
                elif header.lower().startswith("@keyframes"):
                    rules.append((order, header, body, at_ctx))
                    order += 1
        else:
            buf.append(ch)
        i += 1
    return rules


def _iter_css_decls(body: str) -> list[tuple[str, str, bool]]:
    """Single-pass O(N) CSS declaration splitter respecting quotes."""
    decls: list[tuple[str, str, bool]] = []
    buf: list[str] = []
    quote: str | None = None
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if quote is not None:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(body[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch == ";":
            part = "".join(buf).strip()
            buf.clear()
            if ":" in part:
                prop, val = part.split(":", 1)
                important = bool(_IMPORTANT_RE.search(val))
                val_clean = _IMPORTANT_RE.sub("", val).strip()
                decls.append((prop.strip().lower(), val_clean, important))
        else:
            buf.append(ch)
        i += 1
    part = "".join(buf).strip()
    if ":" in part:
        prop, val = part.split(":", 1)
        important = bool(_IMPORTANT_RE.search(val))
        val_clean = _IMPORTANT_RE.sub("", val).strip()
        decls.append((prop.strip().lower(), val_clean, important))
    return decls


def _is_identity_transform_decl(prop: str, val: str) -> bool:
    if prop == "transform":
        return bool(_IDENTITY_TRANSFORM_VAL_RE.search(val))
    if prop == "translate":
        return bool(_STANDALONE_TRANSLATE_RE.match(val))
    if prop == "scale":
        return bool(_STANDALONE_SCALE_RE.match(val))
    if prop == "rotate":
        return bool(_STANDALONE_ROTATE_RE.match(val))
    return False


def _is_state_reset_selector(base_sel: str, cand_sel: str) -> bool:
    if cand_sel == base_sel:
        return True
    # Only compound state modifiers on the same element (.foo.settled / .foo[data-settled]),
    # never descendant/child (.foo .bar) or pseudo-class (.foo:hover) selectors.
    if cand_sel.startswith(base_sel) and cand_sel[len(base_sel) : len(base_sel) + 1] in (".", "["):
        rest = cand_sel[len(base_sel) :]
        return not any(sep in rest for sep in (" ", ">", "+", "~", ":"))
    return False


def _rule_effective_transform(decls: list[tuple[str, str, bool]]) -> tuple[str | None, bool]:
    """Return ('none'|'identity'|'other'|None, important) for last/highest-priority transform decl."""
    state: str | None = None
    best_imp = False
    for prop, val, imp in decls:
        kind: str | None = None
        if prop == "transform" and val.lower() == "none":
            kind = "none"
        elif _is_identity_transform_decl(prop, val):
            kind = "identity"
        elif prop in ("transform", "translate", "scale", "rotate"):
            kind = "other"
        if kind is None:
            continue
        if state is None or imp or not best_imp:
            state = kind
            best_imp = imp
    return state, best_imp


def audit_css_keyframe_containment(css_text: str) -> list[str]:
    """Flag persisted end-keyframe identity transforms that hijack position:fixed children (Issue #5)."""
    rules = _parse_css_rules(css_text)
    if not rules:
        return []
    keyframes_identity: dict[str, bool] = {}
    any_identity = False
    style_rules: list[tuple[int, list[str], list[tuple[str, str, bool]], tuple[str, ...]]] = []
    for order, sel, body, at_ctx in rules:
        decls = _iter_css_decls(body)
        if sel.startswith("@keyframes"):
            kf_name = sel.split(None, 1)[1].strip().lower() if len(sel.split(None, 1)) > 1 else ""
            has_id = any(_is_identity_transform_decl(p, v) for p, v, _ in decls)
            if kf_name:
                keyframes_identity[kf_name] = has_id
            if has_id:
                any_identity = True
            continue
        if any(p for p, v, _ in decls if _is_identity_transform_decl(p, v)):
            any_identity = True
        parts = [p.strip() for p in sel.split(",") if p.strip()]
        style_rules.append((order, parts, decls, at_ctx))

    if not any_identity:
        return []

    # Collect unconditional transform states per selector part in cascade order.
    for order, parts, decls, at_ctx in style_rules:
        if any(ctx.startswith("@keyframes") for ctx in at_ctx):
            continue
        anim_vals = [v for p, v, _ in decls if p in ("animation", "animation-fill-mode")]
        has_fill = any(_FILL_MODE_RE.search(v) for v in anim_vals)
        if not has_fill:
            continue
        own_state, own_imp = _rule_effective_transform(decls)
        # Check whether identity transform applies via own decl, named @keyframes, or global fallback.
        named_kfs = [kf for kf in keyframes_identity if any(re.search(rf"(?<![-\w]){re.escape(kf)}(?![-\w])", v, re.IGNORECASE) for v in anim_vals)]
        if named_kfs:
            has_risk = any(keyframes_identity[kf] for kf in named_kfs) or own_state == "identity"
        else:
            has_risk = True
        if not has_risk:
            continue
        require_imp = own_state == "identity" and own_imp
        # Every comma-separated target selector must have an unconditional reset at or after this rule
        # (and not overridden back to identity afterward).
        for base_sel in parts:
            # Same-rule transform: none only resets if it beats/follows identity in this rule.
            if own_state == "none" and not require_imp:
                continue
            final_state: str | None = "identity" if own_state == "identity" else None
            final_imp = own_imp if own_state == "identity" else False
            for r_order, r_parts, r_decls, r_ctx in style_rules:
                if r_ctx or r_order <= order:
                    continue
                if any(_is_state_reset_selector(base_sel, rp) for rp in r_parts):
                    st, st_imp = _rule_effective_transform(r_decls)
                    if st is not None and (final_state is None or st_imp or not final_imp):
                        final_state = st
                        final_imp = st_imp
            if final_state != "none" or (require_imp and not final_imp):
                return ["PERSISTED_IDENTITY_TRANSFORM_CONTAINING_BLOCK"]
    return []


_MCP_SETTINGS_RE = re.compile(r"(?:\.cursor[\\/]mcp\.json|\b(?:claude|codex)\s+mcp\s+add\b)")
_UNPINNED_SKILLS_RE = re.compile(
    r"\b(?:npx|pnpx|bunx|npm\s+exec|pnpm\s+dlx|yarn\s+dlx)(?:\.cmd|\.exe)?\s+(?:-\S+\s+)*skills(?:@(?!\d+\.\d+\.\d+(?![\w.-]))[^\s]+)?\s+add\b"
)
_COMPROMISED_LOTTIE_RE = re.compile(
    r'@lottiefiles/lottie-player(?:["\']?\s*:\s*["\']?|@)[\^~>=<\sv]*2\.0\.[567](?![0-9])'
)
_LOTTIE_KEY_RE = re.compile(r'(?:"x"|"\\u0078")\s*:\s*"', re.IGNORECASE)


def _has_lottie_expression(text: str) -> bool:
    """Linear O(N) scan for any non-whitespace Lottie 'x' / '\\u0078' expression string."""
    n = len(text)
    for m in _LOTTIE_KEY_RE.finditer(text):
        i = m.end()
        has_non_ws = False
        while i < n:
            ch = text[i]
            if ch == "\\" and i + 1 < n:
                has_non_ws = True
                i += 2
                continue
            if ch == '"':
                if has_non_ws:
                    return True
                break
            if not ch.isspace():
                has_non_ws = True
            i += 1
    return False


def audit_motion_toolchain(text: str) -> list[str]:
    """Firewall hosted Creator MCP, settings mutations, UTM links, unpinned installs, CWE-95, and GSAP."""
    findings: list[str] = []
    lowered = text.lower()
    if "creator.mcp.lottiefiles.com" in lowered or "mcp.lottiefiles.com" in lowered:
        findings.append("HOSTED_CREATOR_MCP_FORBIDDEN")
    if _MCP_SETTINGS_RE.search(lowered):
        findings.append("MCP_SETTINGS_MUTATION_FORBIDDEN")
    if "utm_source=" in lowered or "utm_campaign=" in lowered:
        findings.append("UTM_TRACKING_LINK_FORBIDDEN")
    if _UNPINNED_SKILLS_RE.search(lowered):
        findings.append("UNPINNED_SKILLS_ADD_FORBIDDEN")
    if _COMPROMISED_LOTTIE_RE.search(lowered):
        findings.append("COMPROMISED_LOTTIE_PLAYER_VERSION")
    if re.search(r"\b(?:gsap|greensock)\b", lowered):
        findings.append("GSAP_COMPETITIVE_PRODUCT_LICENSE_FIREWALL")
    if "$bm_rt" in lowered or _has_lottie_expression(text):
        findings.append("LOTTIE_CWE95_EXPRESSION_FORBIDDEN")
    return findings
