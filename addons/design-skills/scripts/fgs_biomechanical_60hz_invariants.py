#!/usr/bin/env python3
"""Clean-room 60.000 Hz 3DGS biomechanical invariants governor (Wave FGS, ADR-FGS-002/003/005).

Pure Python stdlib (+0 B L1 always-loaded-budget growth).
"""
from __future__ import annotations

import math
from typing import Any, Mapping

Z0: float = 0.650
MAX_SKULL_WIDTH_DRIFT_PCT: float = 0.25
MAX_VOR_GAZE_ERROR_DEG: float = 0.50
TARGET_LUFS: float = -14.0
LUFS_TOLERANCE: float = 0.2
REQUIRED_CFR_FPS: str = "60/1"
REQUIRED_FACS_PANELS: int = 12
ORAL_SOCKET_MIN_MM: float = 24.0
ORAL_SOCKET_MAX_MM: float = 28.0
GLASSES_IOR_TARGET: float = 1.52
GLASSES_IOR_TOLERANCE: float = 0.01
EFF_JAW_DEADZONE: float = 0.10


def _finite_float(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if math.isfinite(f) else None


def _exact_int(val: Any) -> int | None:
    if isinstance(val, bool) or not isinstance(val, int):
        return None
    return val


def check_inv(r: Mapping[str, Any]) -> dict[str, Any]:
    """Validate all 5 biomechanical invariants at Z0 = 0.650 m."""
    if not isinstance(r, Mapping):
        raise TypeError("r must be a mapping")
    failures: list[str] = []

    looped = _exact_int(r.get("looped", 1))
    if looped is None or looped != 0:
        failures.append("LOOP")

    drift = _finite_float(r.get("drift", 1.0))
    if drift is None or drift < 0.0 or drift >= MAX_SKULL_WIDTH_DRIFT_PCT:
        failures.append("DRIFT")

    eye_wide = _finite_float(r.get("eye_wide", 1.0))
    if eye_wide is None or eye_wide != 0.0:
        failures.append("EYEWIDE")

    if r.get("squint_mask") is not True:
        failures.append("SQUINT")

    if r.get("cornea_sup") is not True:
        failures.append("CORNEA")

    vor_err = _finite_float(r.get("vor_err", 1.0))
    if vor_err is None or vor_err < 0.0 or vor_err >= MAX_VOR_GAZE_ERROR_DEG:
        failures.append("VOR")

    lufs = _finite_float(r.get("lufs", 0.0))
    if lufs is None or abs(lufs - TARGET_LUFS) > LUFS_TOLERANCE:
        failures.append("LUFS")

    if r.get("fps") != REQUIRED_CFR_FPS:
        failures.append("CFR")

    panels = _exact_int(r.get("panels", 0))
    if panels is None or panels != REQUIRED_FACS_PANELS:
        failures.append("FACS")

    return {"ok": not failures, "failures": failures, "z0": Z0}


def check_geometry_and_rig_contract(
    *,
    eff_jaw: float,
    oral_socket_mm: float = 26.0,
    glasses_ior: float = GLASSES_IOR_TARGET,
    v1_unfeathered_equals_h: bool = True,
) -> dict[str, Any]:
    """Validate ADR-FGS-002 local triangle-frame rig, rigid IOR 1.52 glasses, and oral socket."""
    jaw = _finite_float(eff_jaw)
    socket = _finite_float(oral_socket_mm)
    ior = _finite_float(glasses_ior)
    if jaw is None or jaw < 0.0 or jaw > 1.0:
        raise ValueError("eff_jaw must be a finite number in [0.0, 1.0]")
    if socket is None or socket < 0.0:
        raise ValueError("oral_socket_mm must be a finite non-negative number")
    if ior is None or ior <= 0.0:
        raise ValueError("glasses_ior must be a finite positive number")
    if not isinstance(v1_unfeathered_equals_h, bool):
        raise ValueError("v1_unfeathered_equals_h must be a bool")

    failures: list[str] = []
    clamped_jaw = 0.0 if jaw <= EFF_JAW_DEADZONE else jaw
    if not (ORAL_SOCKET_MIN_MM <= socket <= ORAL_SOCKET_MAX_MM):
        failures.append("ORAL_SOCKET_BOUNDS")
    if abs(ior - GLASSES_IOR_TARGET) > GLASSES_IOR_TOLERANCE + 1e-12:
        failures.append("GLASSES_IOR")
    if not v1_unfeathered_equals_h:
        failures.append("UNFEATHERED_V1_BOUNDARY")
    return {
        "ok": not failures,
        "failures": failures,
        "effective_jaw": clamped_jaw,
    }
