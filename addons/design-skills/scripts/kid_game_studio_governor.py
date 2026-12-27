#!/usr/bin/env python3
"""Kid-Safe Educational Game Synthesis Governor (Wave KGS-CE-E1, +0 B L1).

Pure-stdlib validator: 10 technology families / 11 repos SPDX firewall
(JoltPhysics + JoltPhysics.js = 1 family), ECD stealth assessment, cold-start
FSRS (daily_new_cap <= 7, lock < 1000 reviews), WCAG 2.3.1 (<= 3.0 Hz), age 3-7
touch targets (>= 56/16 px), WebGL2 budget (2048 particles, 64 chunks, 1/60 dt).
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

# 10 families spanning 11 repos (JoltPhysics + JoltPhysics.js).
TEN_REPO_SPDX_LEDGER: tuple[dict[str, str], ...] = (
    {"repo": "turanszkij/WickedEngine", "ref": "v0.72.156 @ accaa68", "spdx": "MIT", "sub_asset_guard": "OFL-1.1 font subsetting"},
    {"repo": "effekseer/Effekseer", "ref": "v1.80.8 @ b570008", "spdx": "MIT", "sub_asset_guard": "block DXLib samples"},
    {"repo": "jrouwe/JoltPhysics", "ref": "v5.6.0 @ e77f1755", "spdx": "MIT", "sub_asset_guard": "fixed-step determinism"},
    {"repo": "jrouwe/JoltPhysics.js", "ref": "1.1.1 @ cccf9d5", "spdx": "MIT", "sub_asset_guard": "WASM memory cap"},
    {"repo": "TokisanGames/Terrain3D", "ref": "v1.1.0-stable", "spdx": "MIT", "sub_asset_guard": "clean-room heightmap"},
    {"repo": "Zylann/godot_voxel", "ref": "v1.7 @ 5c13111", "spdx": "MIT", "sub_asset_guard": "chunks <= 64"},
    {"repo": "RodZill4/material-maker", "ref": "1.8 @ 7d6daae", "spdx": "MIT", "sub_asset_guard": "block CC-BY-SA & display export"},
    {"repo": "recastnavigation/recastnavigation", "ref": "v1.6.0 @ 6dc1667", "spdx": "Zlib", "sub_asset_guard": "convex navmesh"},
    {"repo": "guillaumeblanc/ozz-animation", "ref": "0.17.0 @ 744eb9d9", "spdx": "MIT", "sub_asset_guard": "block fbx2ozz; gltf2ozz only"},
    {"repo": "zeux/meshoptimizer", "ref": "v1.3 @ 9e1f07b", "spdx": "MIT", "sub_asset_guard": "EXT_meshopt version == 0"},
    {"repo": "Auburn/FastNoiseLite", "ref": "v1.1.1 @ 7ccfbc1", "spdx": "MIT", "sub_asset_guard": "32-bit seeded RNG"},
)
ALLOWED_SPDX = frozenset({"MIT", "Zlib", "CC0-1.0", "Apache-2.0", "BSD-3-Clause", "OFL-1.1"})
BLOCKED_SPDX_SUBSTRINGS = ("CC-BY-SA", "GPL", "LGPL", "AGPL", "PROPRIETARY", "DXLIB")
BLOCKED_TOOLS = frozenset({"fbx2ozz", "fbx_sdk", "autodesk_fbx_sdk", "export_material_display"})
FORBIDDEN_PEDAGOGY_PATTERNS = frozenset({
    "quiz_popup_interrupt", "chocolate_covered_broccoli", "blocking_trivia_modal", "paywall_hint_popup",
})


@dataclass(frozen=True)
class ValidationReport:
    ok: bool
    violations: tuple[str, ...] = ()


def _fnum(v: Any, d: float = 0.0) -> float | None:
    raw = d if v is None else v
    if isinstance(raw, bool):
        return None
    try:
        n = float(raw)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _nint(v: Any, d: int = 0) -> int | None:
    raw = d if v is None else v
    return None if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0 else raw


def validate_spdx_firewall(manifest: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    deps = manifest.get("dependencies", [])
    if not isinstance(deps, list):
        return ["dependencies must be a list"]
    for i, dep in enumerate(deps):
        if not isinstance(dep, dict):
            errs.append(f"SPDX_INVALID_ENTRY: dep[{i}]")
            continue
        name, spdx = str(dep.get("name", f"dep[{i}]")), str(dep.get("spdx", "")).strip()
        up = spdx.upper()
        if any(b in up for b in BLOCKED_SPDX_SUBSTRINGS):
            errs.append(f"SPDX_FIREWALL_BLOCK: {name} ({spdx!r})")
        elif spdx not in ALLOWED_SPDX:
            errs.append(f"SPDX_UNKNOWN: {name} ({spdx!r})")
        if dep.get("source_registry") == "materialmaker.org" and "CC-BY-SA" in up:
            errs.append(f"SPDX_SHAREALIKE_GRAPH_BLOCK: {name}")
        if dep.get("uses_dxlib_sample"):
            errs.append(f"DXLIB_SAMPLE_BLOCK: {name}")
        if dep.get("requires_display_export"):
            errs.append(f"HEADLESS_EXPORT_BLOCK: {name}")
        tool = str(dep.get("converter_tool", "")).strip().lower()
        if tool in BLOCKED_TOOLS:
            errs.append(f"PROPRIETARY_TOOL_BLOCK: {name} ({tool!r})")
        if "ext_meshopt_compression_version" in dep:
            ver = dep["ext_meshopt_compression_version"]
            if ver != 0 or isinstance(ver, bool):
                errs.append(f"MESHOPT_VERSION_BLOCK: {name} ({ver!r})")
        if spdx == "OFL-1.1" and dep.get("font_subset_renamed") is False:
            errs.append(f"OFL_FONT_GUARD: {name}")
    return errs


def validate_ecd_and_fsrs(spec: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    mode = str(spec.get("pedagogy_mode", "")).strip().lower()
    if mode in FORBIDDEN_PEDAGOGY_PATTERNS:
        errs.append(f"PEDAGOGY_BLOCK: {mode!r}")
    mechs = spec.get("mechanics", [])
    if isinstance(mechs, list):
        errs.extend(f"PEDAGOGY_BLOCK: {p!r}" for p in mechs if str(p).strip().lower() in FORBIDDEN_PEDAGOGY_PATTERNS)
    if mode == "ecd_stealth":
        if not spec.get("evidence_rules"):
            errs.append("ECD_MISSING_EVIDENCE_RULES")
        if not spec.get("competency_targets"):
            errs.append("ECD_MISSING_COMPETENCIES")
    fsrs = spec.get("fsrs", {})
    if isinstance(fsrs, dict):
        cap = _nint(fsrs.get("daily_new_cap", 0))
        if cap is None or cap > 7:
            errs.append(f"FSRS_DAILY_CAP_EXCEEDED: {fsrs.get('daily_new_cap')!r}")
        cnt = _nint(fsrs.get("review_count", 0))
        if cnt is None:
            errs.append(f"FSRS_REVIEW_COUNT_INVALID: {fsrs.get('review_count')!r}")
        elif fsrs.get("personal_fitting_enabled") and cnt < 1000:
            errs.append(f"FSRS_COLD_START_LOCK: {cnt} < 1000")
    return errs


def validate_accessibility_and_budget(spec: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    hz = _fnum(spec.get("max_flash_hz", 0.0))
    if hz is None or hz < 0.0 or hz > 3.0:
        errs.append(f"WCAG_231_PSE_BLOCK: {spec.get('max_flash_hz')!r}")
    if str(spec.get("age_band", "8-12")).strip() == "3-7":
        tgt, gap = _fnum(spec.get("min_touch_target_px", 0)), _fnum(spec.get("min_touch_gap_px", 0))
        if tgt is None or tgt < 56.0:
            errs.append(f"MOTOR_TARGET_TOO_SMALL: {spec.get('min_touch_target_px')!r}")
        if gap is None or gap < 16.0:
            errs.append(f"MOTOR_GAP_TOO_SMALL: {spec.get('min_touch_gap_px')!r}")
        if spec.get("requires_mandatory_text_reading"):
            errs.append("READING_GATE_BLOCK")
        if not spec.get("has_icon_audio_cues"):
            errs.append("CUE_MISSING")
    b = spec.get("webgl2_budget", {})
    if isinstance(b, dict) and b:
        pt, ch = _nint(b.get("particles", 0)), _nint(b.get("voxel_chunks", 0))
        if pt is None or pt > 2048:
            errs.append(f"BUDGET_PARTICLES: {b.get('particles')!r}")
        if ch is None or ch > 64:
            errs.append(f"BUDGET_VOXEL_CHUNKS: {b.get('voxel_chunks')!r}")
        dt, cl = _fnum(b.get("fixed_dt_s", 1.0 / 60.0)), _fnum(b.get("max_frame_clamp_s", 0.050))
        if dt is None or abs(dt - 1.0 / 60.0) > 1e-6:
            errs.append(f"BUDGET_FIXED_DT: {b.get('fixed_dt_s')!r}")
        if cl is None or cl <= 0.0 or cl > 0.050:
            errs.append(f"BUDGET_FRAME_CLAMP: {b.get('max_frame_clamp_s')!r}")
    return errs


def evaluate_game_spec(spec: dict[str, Any]) -> ValidationReport:
    v = validate_spdx_firewall(spec) + validate_ecd_and_fsrs(spec) + validate_accessibility_and_budget(spec)
    return ValidationReport(ok=not v, violations=tuple(v))
