#!/usr/bin/env python3
"""Kid-Safe Educational Game Synthesis Governor (Wave KGS-CE-E1, +0 B L1).

Pure-stdlib: 10 families/11 repos SPDX firewall (JoltPhysics + .js = 1 family),
ECD stealth gate, cold-start FSRS (cap <= 7, lock < 1000), WCAG 2.3.1 (<= 3 Hz),
age 3-7 targets (>= 56/16 px), WebGL2 budget (2048 pts, 64 chunks, 1/60 dt).
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import PurePosixPath
import shlex
from typing import Any

# 10 families spanning 11 repos (JoltPhysics + JoltPhysics.js).
TEN_REPO_SPDX_LEDGER: tuple[dict[str, str], ...] = tuple(
    dict(zip(("repo", "ref", "spdx", "sub_asset_guard"), r))
    for r in (
        ("turanszkij/WickedEngine", "v0.72.156 @ accaa68", "MIT", "OFL-1.1 font subsetting"),
        ("effekseer/Effekseer", "v1.80.8 @ b570008", "MIT", "block DXLib samples"),
        ("jrouwe/JoltPhysics", "v5.6.0 @ e77f1755", "MIT", "fixed-step determinism"),
        ("jrouwe/JoltPhysics.js", "1.1.1 @ cccf9d5", "MIT", "WASM memory cap"),
        ("TokisanGames/Terrain3D", "v1.1.0-stable", "MIT", "clean-room heightmap"),
        ("Zylann/godot_voxel", "v1.7 @ 5c13111", "MIT", "chunks <= 64"),
        ("RodZill4/material-maker", "1.8 @ 7d6daae", "MIT", "block CC-BY-SA & display export"),
        ("recastnavigation/recastnavigation", "v1.6.0 @ 6dc1667", "Zlib", "convex navmesh"),
        ("guillaumeblanc/ozz-animation", "0.17.0 @ 744eb9d9", "MIT", "block fbx2ozz; gltf2ozz only"),
        ("zeux/meshoptimizer", "v1.3 @ 9e1f07b", "MIT", "EXT_meshopt version == 0"),
        ("Auburn/FastNoiseLite", "v1.1.1 @ 7ccfbc1", "MIT", "32-bit seeded RNG"),
    )
)
ALLOWED_SPDX = frozenset({"MIT", "Zlib", "CC0-1.0", "Apache-2.0", "BSD-3-Clause", "OFL-1.1"})
BLOCKED_SPDX_SUBSTRINGS = ("CC-BY-SA", "GPL", "LGPL", "AGPL", "PROPRIETARY", "DXLIB")
BLOCKED_TOOLS = frozenset({"fbx2ozz", "fbx_sdk", "autodesk_fbx_sdk", "export_material_display", "--export-material"})
FORBIDDEN_PEDAGOGY_PATTERNS = frozenset({
    "quiz_popup_interrupt", "chocolate_covered_broccoli", "blocking_trivia_modal", "paywall_hint_popup",
})


@dataclass(frozen=True)
class ValidationReport:
    ok: bool
    violations: tuple[str, ...] = ()


def _fnum(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _nint(v: Any) -> int | None:
    return None if isinstance(v, bool) or not isinstance(v, int) or v < 0 else v


def validate_spdx_firewall(manifest: dict[str, Any]) -> list[str]:
    deps = manifest.get("dependencies", [])
    if not isinstance(deps, list):
        return ["dependencies must be a list"]
    errs: list[str] = []
    for i, d in enumerate(deps):
        if not isinstance(d, dict):
            errs.append(f"SPDX_INVALID_ENTRY: dep[{i}]"); continue
        nm, sp = str(d.get("name", f"dep[{i}]")), str(d.get("spdx", "")).strip()
        up = sp.upper()
        if any(b in up for b in BLOCKED_SPDX_SUBSTRINGS):
            errs.append(f"SPDX_FIREWALL_BLOCK: {nm} ({sp!r})")
        elif sp not in ALLOWED_SPDX:
            errs.append(f"SPDX_UNKNOWN: {nm} ({sp!r})")
        if str(d.get("source_registry", "")).strip().lower() == "materialmaker.org" and "CC-BY-SA" in up:
            errs.append(f"SPDX_SHAREALIKE_GRAPH_BLOCK: {nm}")
        if d.get("uses_dxlib_sample"):
            errs.append(f"DXLIB_SAMPLE_BLOCK: {nm}")
        if d.get("requires_display_export"):
            errs.append(f"HEADLESS_EXPORT_BLOCK: {nm}")
        raw_tool = d.get("converter_tool", "")
        def _flat(v: Any) -> list[str]:
            if isinstance(v, (list, tuple)):
                return [s for x in v for s in _flat(x)]
            if isinstance(v, dict):
                return [s for k, val in v.items() for s in (*_flat(k), *_flat(val))]
            return [str(v)] if v not in (None, "") else []
        def _blocked(cand: str) -> bool:
            nc = cand.strip().strip("'\"").lower().replace("\\", "/")
            if not nc:
                return False
            if nc in BLOCKED_TOOLS or nc.replace(" ", "_") in BLOCKED_TOOLS:
                return True
            if PurePosixPath(nc).name.removesuffix(".exe").replace(" ", "_") in BLOCKED_TOOLS:
                return True
            return False
        hit = ""
        for item in _flat(raw_tool):
            ni = item.strip().lower().replace("\\", "/")
            if _blocked(ni) or any(_blocked(s) for s in ni.split("/")):
                hit = ni; break
            try:
                toks = shlex.split(ni)
            except ValueError:
                toks = ni.split()
            for tok in toks:
                head, sep, rhs = tok.partition("=")
                segs = (tok, head, *head.split("/"), *((rhs, *rhs.split("/")) if sep else ()))
                if any(_blocked(s) for s in segs):
                    hit = tok; break
                nt = tok
                for ch in (";", "&", "|", "$", ",", "(", ")", "`", "/"):
                    nt = nt.replace(ch, " ")
                for part in nt.split():
                    ph, psep, pr = part.partition("=")
                    if _blocked(part) or _blocked(ph) or (psep and _blocked(pr)):
                        hit = part; break
                if hit:
                    break
            if hit:
                break
        if hit:
            errs.append(f"PROPRIETARY_TOOL_BLOCK: {nm} ({hit!r})")
        if "ext_meshopt_compression_version" in d:
            ver = d["ext_meshopt_compression_version"]
            if isinstance(ver, bool) or not isinstance(ver, int) or ver != 0:
                errs.append(f"MESHOPT_VERSION_BLOCK: {nm} ({ver!r})")
        if sp == "OFL-1.1" and d.get("font_subset_renamed") is not True:
            errs.append(f"OFL_FONT_GUARD: {nm}")
    return errs


def validate_ecd_and_fsrs(spec: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    mode = str(spec.get("pedagogy_mode", "")).strip().lower()
    if mode in FORBIDDEN_PEDAGOGY_PATTERNS:
        errs.append(f"PEDAGOGY_BLOCK: {mode!r}")
    mechs = spec.get("mechanics", [])
    if not isinstance(mechs, list):
        errs.append("PEDAGOGY_INVALID_MECHANICS")
    else:
        errs.extend(f"PEDAGOGY_BLOCK: {p!r}" for p in mechs if str(p).strip().lower() in FORBIDDEN_PEDAGOGY_PATTERNS)
    if mode == "ecd_stealth":
        for k, code in (("evidence_rules", "ECD_MISSING_EVIDENCE_RULES"), ("competency_targets", "ECD_MISSING_COMPETENCIES")):
            if not spec.get(k):
                errs.append(code)
    fs = spec.get("fsrs", {})
    if not isinstance(fs, dict):
        errs.append("FSRS_INVALID_OBJECT")
    else:
        cap, cnt = _nint(fs.get("daily_new_cap", 0)), _nint(fs.get("review_count", 0))
        if cap is None or cap > 7:
            errs.append(f"FSRS_DAILY_CAP_EXCEEDED: {fs.get('daily_new_cap')!r}")
        if cnt is None:
            errs.append(f"FSRS_REVIEW_COUNT_INVALID: {fs.get('review_count')!r}")
        elif fs.get("personal_fitting_enabled") and cnt < 1000:
            errs.append(f"FSRS_COLD_START_LOCK: {cnt} < 1000")
    return errs


def validate_accessibility_and_budget(spec: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    hz = _fnum(spec.get("max_flash_hz", 0.0))
    if hz is None or hz < 0.0 or hz > 3.0:
        errs.append(f"WCAG_231_PSE_BLOCK: {spec.get('max_flash_hz')!r}")
    if str(spec.get("age_band", "8-12")).strip().replace("\u2013", "-").replace("\u2014", "-") == "3-7":
        tgt, gap = _fnum(spec.get("min_touch_target_px", 0)), _fnum(spec.get("min_touch_gap_px", 0))
        if tgt is None or tgt < 56.0:
            errs.append(f"MOTOR_TARGET_TOO_SMALL: {spec.get('min_touch_target_px')!r}")
        if gap is None or gap < 16.0:
            errs.append(f"MOTOR_GAP_TOO_SMALL: {spec.get('min_touch_gap_px')!r}")
        if spec.get("requires_mandatory_text_reading"):
            errs.append("READING_GATE_BLOCK")
        if spec.get("has_icon_audio_cues") is not True:
            errs.append("CUE_MISSING")
    b = spec.get("webgl2_budget", {})
    if not isinstance(b, dict):
        errs.append("BUDGET_INVALID_OBJECT")
    elif b:
        pt, ch = _nint(b.get("particles", 0)), _nint(b.get("voxel_chunks", 0))
        dt, cl = _fnum(b.get("fixed_dt_s", 1.0 / 60.0)), _fnum(b.get("max_frame_clamp_s", 0.050))
        for cond, msg in (
            (pt is None or pt > 2048, f"BUDGET_PARTICLES: {b.get('particles')!r}"),
            (ch is None or ch > 64, f"BUDGET_VOXEL_CHUNKS: {b.get('voxel_chunks')!r}"),
            (dt is None or abs(dt - 1.0 / 60.0) > 1e-6, f"BUDGET_FIXED_DT: {b.get('fixed_dt_s')!r}"),
            (cl is None or cl <= 0.0 or cl > 0.050, f"BUDGET_FRAME_CLAMP: {b.get('max_frame_clamp_s')!r}"),
        ):
            if cond:
                errs.append(msg)
    return errs


def evaluate_game_spec(spec: dict[str, Any]) -> ValidationReport:
    v = validate_spdx_firewall(spec) + validate_ecd_and_fsrs(spec) + validate_accessibility_and_budget(spec)
    return ValidationReport(ok=not v, violations=tuple(v))
